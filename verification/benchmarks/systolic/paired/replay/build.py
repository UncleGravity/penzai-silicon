# SPDX-License-Identifier: Apache-2.0
"""Build release or trial engine against the Penzai verilator transport."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

# Probe the settled low phase immediately before the rising edge. The first
# 32 counters count clocks by engine state. Next come five access classes
# per owner (W, X, Sw, Sx, Y), link activity and split Y read/write counts.
SINGLE_BANK = """
        const bool scale = state == 7;
        const unsigned mask = root->fp32_matmul_endpoint__DOT__banks__DOT__mem_write;
        if (std::popcount(grant) > 1) std::abort();
"""
COUNTERS = """
        auto* const root = dut_->rootp;
        const unsigned state = root->fp32_matmul_endpoint__DOT__engine__DOT__state;
        if (state >= 32) std::abort();
        ++samples[state];
        const auto grant = static_cast<unsigned>(root->fp32_matmul_endpoint__DOT__mem_valid &
                                                   root->fp32_matmul_endpoint__DOT__mem_ready);
        /* bank probes */
        for (unsigned left = grant; left; left &= left - 1) {
            const auto bank = static_cast<unsigned>(std::countr_zero(left));
            const auto off = (root->fp32_matmul_endpoint__DOT__banks__DOT__mem_addr >> (10u*bank)) & 1023u;
            const auto kind = bank < 2 ? 0u : bank == 3 ? 4u : off < 512 ? 1u : off < 640 ? 2u : 3u;
            const bool eng = root->fp32_matmul_endpoint__DOT__compute_busy &&
                (bank >= 2 || bank == root->fp32_matmul_endpoint__DOT__active_wbank);
            const bool wr = mask & (1u << bank);
            ++samples[32+kind+(eng ? 0u : 5u)];
            if (!eng && state==6) ++samples[42];
            if (eng && bank==3) ++samples[45+wr];
            if (!eng && bank==3) ++samples[47+wr];
            if (eng && bank==3 && scale) ++samples[49+wr];
            if (wr) ++samples[51];
        }
        if (dut_->h2c_valid && dut_->h2c_ready) ++samples[43];
        if (dut_->c2h_valid && dut_->c2h_ready) ++samples[44];
"""


def patch(s, before, after):
    if s.count(before) != 1:
        raise ValueError(f"Unexpected source, check the pinned version near {before!r}")
    return s.replace(before, after)


def build(args, *, variant=None, probes=SINGLE_BANK):
    root = args.silicon.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rt = args.penzai.resolve() / "runtime"
    rtl = root / "hardware/ip/accelerator"
    core = rtl / "core"
    platform = rtl / "platform"
    replay = args.qad.resolve() / "penzai_replay.cpp"
    engine = (args.engine or (core / "fp32_matmul_engine.sv")).resolve()
    endpoint = ((variant or platform) / "fp32_matmul_endpoint.sv").read_text()
    if args.overlap is not None:
        endpoint = patch(
            endpoint,
            "fp32_matmul_engine engine (",
            f"fp32_matmul_engine #(.OVERLAP({args.overlap})) engine (",
        )
    (out / "fp32_matmul_endpoint.sv").write_text(endpoint)
    if args.overlap is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from stage import release_engine

        (out / engine.name).write_bytes(release_engine(root))
    else:
        (out / engine.name).write_bytes(engine.read_bytes())
    arbiter_path = platform / "fp32_bank_arbiter.sv"
    if variant is not None:
        arbiter_path = out / arbiter_path.name
        arbiter_path.write_bytes((variant / arbiter_path.name).read_bytes())
    tr = (rt / "drivers/asic_verilator.cpp").read_text()
    tr = patch(
        tr,
        "namespace penzai {",
        'extern "C" unsigned long long samples[64];\nunsigned long long samples[64]{};\nnamespace penzai {',
    )
    counters = patch(COUNTERS, "        /* bank probes */\n", probes)
    tr = patch(tr, "        dut_->clk = 1;", counters + "        dut_->clk = 1;")
    (out / "counters.cpp").write_text(tr)
    vobj = out / "obj"
    rtl_files = [
        core / "fp32_weight_unpack.sv",
        core / "fp32_block_scaler.sv",
        core / "fp32_epilogue.sv",
        out / engine.name,
        core / "fp32_memory_controller.sv",
        platform / "link_frontend.sv",
        arbiter_path,
        platform / "matmul_scratchpad.sv",
        out / "fp32_matmul_endpoint.sv",
    ]

    def run(cmd):
        subprocess.run(
            cmd, check=True, cwd=out, env={**os.environ, "CCACHE_DISABLE": "1"}
        )

    run(
        [
            "verilator",
            "--cc",
            "--build",
            "-j",
            "2",
            "-O3",
            "-Wall",
            "-Wno-DECLFILENAME",
            "-DBEHAVIORAL_SRAM",
            "-DSYNCHRONOUS_STATE_RESET",
            "-DFP32_PHASE_GATES",
            "-DMATMUL_SINGLE_LOAD_INGRESS",
            "--Mdir",
            vobj,
            "--top-module",
            "fp32_matmul_endpoint",
            *rtl_files,
        ]
    )
    vinc = (
        Path(
            re.search(
                "^VERILATOR_ROOT = (.+)$",
                (vobj / "Vfp32_matmul_endpoint.mk").read_text(),
                flags=re.MULTILINE,
            )[1]
        )
        / "include"
    )
    cmd = [
        "c++",
        "-std=c++20",
        "-fPIC",
        "-O3",
        "-I",
        rt / "include",
        "-shared",
        rt / "core/packing.cpp",
        rt / "core/asic_tiler.cpp",
        rt / "drivers/asic_wire.cpp",
    ]
    run(
        [
            *cmd,
            "-DPENZAI_WITH_VERILATOR",
            "-isystem",
            vobj,
            "-isystem",
            vinc,
            "-isystem",
            vinc / "vltstd",
            "counters.cpp",
            replay,
            vobj / "Vfp32_matmul_endpoint__ALL.a",
            *[
                vobj / (x + ".o")
                for x in ["verilated", "verilated_threads", "verilated_dpi"]
            ],
            "-o",
            "rtl.so",
        ]
    )
    if args.cpu:
        cpu = patch(
            replay.read_text(),
            "auto transport = make_verilator_asic_transport();",
            "auto transport = make_cpu_ref_transport();",
        )
        cpu = patch(cpu, "return fail(transport.error());", "return 3;")
        cpu = patch(cpu, "std::move(transport.value())", "std::move(transport)")
        (out / "cpu.cpp").write_text(cpu)
        run([*cmd, rt / "drivers/cpu_ref.cpp", "cpu.cpp", "-o", "cpu.so"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ["silicon", "qad", "penzai", "out"]:
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--engine", type=Path)
    parser.add_argument("--overlap", type=int, choices=[0, 1])
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    if args.engine and args.overlap is None:
        parser.error("--engine requires --overlap 0 (cached) or 1 (streamed)")
    build(args)
