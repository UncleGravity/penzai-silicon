# SPDX-License-Identifier: Apache-2.0
"""Verify one staged pipeline against sync cycle-by-cycle or against the architectural model."""

import argparse
import hashlib
import random
import re
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))

from verification.benchmarks.systolic.dual.stage import ENGINES
from verification.sim import test_fp32_endpoint as endpoint
from verification.sim import test_fp32_stream as stream

ENGINE = "fp32_matmul_engine.sv"
ARB = "fp32_bank_arbiter.sv"
ENDPOINT = "fp32_matmul_endpoint.sv"
COMMON = ["-DSYNCHRONOUS_STATE_RESET", "-DFP32_PHASE_GATES", "-Wno-TIMESCALEMOD", "-Wno-DECLFILENAME"]


def vectors(out):
    original = stream.cases

    def cases(m):
        yield from original(m)
        # Small asymmetric panels and paired-row tails across both weight banks.
        rng = random.Random(0x5232)
        for fmt in m.VALID_WFORMATS:
            for n in (1, 2, 3, 7, 15, 18, 29, 31, 33, 49, 63):
                k = 32 * rng.randint(1, min(4, 8 // ((n + 15) // 16)))
                yield (
                    m.FP32Descriptor(
                        rng.choice((1, 2, 3, 5)),
                        n,
                        k,
                        bool(n & 1),
                        fmt,
                        rng.randrange(3),
                        rng.randrange(2),
                        rng.choice(m.VALID_ACT_MODES),
                    ),
                    0,
                )

    with patch.object(stream, "cases", cases):
        stream.write_vectors(ROOT, out / "vectors.txt")


def restart(exe, work):
    """Reset during computation, check that no stale response survives, then run a new job."""
    script = endpoint.WireScript()
    m = endpoint.m
    job = m.FP32Descriptor(8, 32, 128, True, m.WFORMAT_Q8_0)
    # Both compute and an unrelated host transfer are in flight across reset.
    script.write_mem(m.BANK0_BASE, b"\x01" * 4096)
    script.write_mem(m.X_BASE, b"\x01" * 1024)
    script.write_mem(m.SX_BASE, b"\x00\x3c" * 32)
    script.write_mem(m.SW_BASE, b"\x00\x3c" * 64)
    stops = (1, 13, 29, 51, 85, 145, 173, 255, 343, 511, 827)
    for stop in stops:
        script.launch_tile(job)
        script.stats(f"busy{stop}")
        script.send_words(m.proto_request(m.OP_WRITE, m.BANK1_BASE, 4096))
        script.expect_rx(endpoint.status_frame(m.STATUS_ACCEPT))
        script.send_words([0x55AA1234] * stop)
        script.reset()
        script.v3_info()
        script.stats(f"reset{stop}")
    script.run_tile(job)
    script.read_mem(m.Y_BASE, struct.pack("<f", 128.0) * 256)
    # A small operation retires while the host is still writing the inactive bank.
    script.launch_tile(m.FP32Descriptor(2, 16, 32, True, m.WFORMAT_Q8_0))
    script.write_mem(m.BANK1_BASE, bytes(4096))
    script.wait_done()
    (work / "restart.bin").write_bytes(script.buf)
    result = subprocess.run(
        [exe, "restart.bin", "restart.rx"],
        cwd=work,
        timeout=30,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    )
    print(result.stdout.strip())
    out = endpoint.verify_output(script, (work / "restart.rx").read_bytes())
    for stop in stops:
        assert m.decode_stats(out[f"busy{stop}"])["busy"]
        stats = m.decode_stats(out[f"reset{stop}"])
        assert not stats["busy"] and not stats["last_valid"] and stats["sram_ops"] == 0
    assert int(re.search(r"SIMULTANEOUS_RESETS=(\d+)", result.stdout)[1]) > 0
    print("PASS endpoint warm reset while busy, STATS clear, restart and readback")


def staged(root, name):
    """Accept flat files or an isolated stage.py tree."""
    flat = root / name
    if flat.is_file():
        return flat
    return root / "hardware/ip/accelerator" / ("core" if name == ENGINE else "platform") / name


def run(args, work):
    rtl = {Path(f).name: ROOT / f for f in endpoint.RTL_SOURCES}
    for name in (ENGINE, ARB, ENDPOINT):
        rtl[name] = staged(args.stage, name)
    gold = []
    flags = [*COMMON, "-j", str(args.jobs)]
    if args.mode == "exact":
        fast = "3164ee4b849e58c82f39cf6cdf1600d0f562c15946b0c9c3deb3a670bc0109a8"
        guard = "e2c5b43303893fe29d393b15b8c416faa8a8d724489d8c836e2664d79b861b96"
        reference = hashlib.sha256(staged(args.sync, ENGINE).read_bytes()).hexdigest()
        if reference not in (ENGINES["sync"], fast, guard):
            raise ValueError("Expected the staged sync, fast or guard reference")
        if reference == guard:
            flags += ["--assert", "-DCHECK_ACC_GATES"]
        names = {ENGINE: "sync_engine", ARB: "sync_banks", ENDPOINT: "sync_endpoint"}
        for filename, top in names.items():
            text = staged(args.sync, filename).read_text()
            for old, new in names.items():
                text = re.sub(r"\b" + Path(old).stem + r"\b", new, text)
            if reference in (fast, guard):
                for module in ("operand_fetch", "compute_array", "scale_accumulate"):
                    text = re.sub(r"\b" + module + r"\b", "ref_" + module, text)
            gold.append(work / (top + ".sv"))
            gold[-1].write_text(text)
        flags.append("-DCHECK_EXACT")
    elif args.mode == "paired":
        flags.append("-DCHECK_PAIR")

    def build(cmd):
        with (work / "build.log").open("a") as log:
            result = subprocess.run(
                ["verilator", *flags, *cmd], check=False, cwd=work, stdout=log, stderr=subprocess.STDOUT
            )
        if result.returncode:
            raise RuntimeError((work / "build.log").read_text()[-2400:])

    if not args.endpoint_only:
        vectors(work)
        build(
            [
                "--binary",
                "--timing",
                "--top-module",
                "pipeline_engine_tb",
                HERE / "engine_tb.sv",
                *gold[:1],
                *(
                    rtl[f]
                    for f in (ENGINE, "fp32_block_scaler.sv", "fp32_epilogue.sv", "fp32_weight_unpack.sv")
                ),
            ]
        )
        for seed in args.seeds:
            subprocess.run(
                ["obj_dir/Vpipeline_engine_tb", f"+verilator+seed+{seed}"],
                cwd=work,
                timeout=120,
                check=True,
            )
    if args.engine_only:
        return
    # Existing wire driver and model check the same payloads and STATS. The bound
    # monitor samples accepted banks before the edge and checks legal pair types.
    cpp = (ROOT / "verification/sim/fp32_endpoint_tb.cpp").read_text()
    assert cpp.count("if (pop > 1)") == 1
    if args.mode == "paired":
        cpp = cpp.replace("if (pop > 1)", "if (pop > 2)")
    marker = '    std::printf("TOTAL_CYCLES='
    assert cpp.count(marker) == 1
    cpp = cpp.replace(marker, "    h.dut.final();\n" + marker)
    driver = work / "driver.cpp"
    driver.write_text(cpp)
    build(
        [
            "--cc",
            "--exe",
            "--build",
            "--Mdir",
            "endpoint",
            "--top-module",
            "fp32_matmul_endpoint",
            "-DBEHAVIORAL_SRAM",
            "-DMATMUL_SINGLE_LOAD_INGRESS",
            *rtl.values(),
            *gold,
            HERE / "endpoint_checks.sv",
            driver,
        ]
    )
    exe = work / "endpoint/Vfp32_matmul_endpoint"

    def reuse(path, **_opts):
        path.mkdir(parents=True, exist_ok=True)
        return exe

    with (
        patch.object(endpoint, "ROOT", work),
        patch.object(endpoint, "build_sim", reuse),
        patch.object(sys, "argv", ["test_fp32_endpoint.py", "--phase-gates"]),
    ):
        try:
            endpoint.main()
        except subprocess.CalledProcessError as error:
            print(error.stdout, error.stderr)
            raise
    restart(exe, work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path, help="Staged engine, arbiter and endpoint sources")
    parser.add_argument("mode", choices=("exact", "single", "paired"))
    parser.add_argument("--sync", type=Path, default=ROOT / "build/asic/shohin-v2-dual/sync/sources")
    parser.add_argument("-j", "--jobs", type=int, default=2)
    parser.add_argument("--seeds", type=int, nargs="+", default=[803])
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--engine-only", action="store_true")
    only.add_argument("--endpoint-only", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Python assertions must be enabled")

    args.sync = args.sync.resolve()
    args.stage = args.stage.resolve()
    with TemporaryDirectory(prefix="pipeline-check-") as work:
        run(args, Path(work))
