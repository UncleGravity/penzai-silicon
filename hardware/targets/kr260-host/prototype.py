#!/usr/bin/env python3
"""Prepare/review the supervised link exerciser and pack the Rev 3 ECP5 image.

Reuses the existing audited host recipe/reviewer; never programs either board.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import kr260_prepare as prepare
import kr260_review as review

ROOT = Path(__file__).resolve().parents[3]
EXTRA_SOURCES = {"hardware/targets/kr260-host/rtl/link_test_engine.sv", "hardware/targets/kr260-host/rtl/kr260_link_test_top.sv",
                 "hardware/targets/kr260-host/prototype.py", "hardware/targets/kr260-host/kr260_review.py"}
HOST_SOURCES = review.SOURCE_NAMES | EXTRA_SOURCES
HOST_STAGED = (review.STAGED_NAMES - {"kr260_timing_top.sv"}) | {
    "kr260_link_test_top.sv", "link_test_engine.sv"}
PHASE_SOURCES = {"hardware/targets/kr260-host/rtl/kr260_sample_clock.sv", "hardware/targets/kr260-host/bench_phase.tcl",
                 "hardware/targets/kr260-host/bench_review.py"}
PHASE_STAGED = {"kr260_sample_clock.sv", "bench_phase.tcl"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Base Vivado recipe changed; review prototype adaptation: " + old[:80])
    return text.replace(old, new, 1)


def host_recipe(phase_sweep=False):
    text = (ROOT / "hardware/targets/kr260-host/kr260.tcl").read_text()
    text = replace_once(text, "[file join $input_dir kr260_timing_top.sv]",
                        "[file join $input_dir kr260_link_test_top.sv] [file join $input_dir link_test_engine.sv]")
    text = replace_once(text, "set_property top kr260_timing_top", "set_property top kr260_link_test_top")
    start = text.index("    set_property -dict [list \\\n        CONFIG.C_NUM_PROBE_IN")
    end = text.index("    generate_target all", start)
    widths_in = [4, 32, 64, 8, 32, 16, 4, 4]
    widths_out = [1, 1, 1, 1, 32, 1, 1]
    if phase_sweep:
        widths_in += [9, 4]
        widths_out += [9, 1]
    properties = {"C_NUM_PROBE_IN": len(widths_in), "C_NUM_PROBE_OUT": len(widths_out)}
    properties.update({f"C_PROBE_IN{i}_WIDTH": w for i, w in enumerate(widths_in)})
    properties.update({f"C_PROBE_OUT{i}_WIDTH": w for i, w in enumerate(widths_out)})
    properties.update({f"C_PROBE_OUT{i}_INIT_VAL": "0x0" for i in range(len(widths_out))})
    block = "    set_property -dict [list \\\n" + " \\\n".join(f"        CONFIG.{key} {{{value}}}" for key, value in properties.items())
    text = text[:start] + block + "] [get_ips host_vio]\n" + text[end:]
    if phase_sweep:
        text = replace_once(text, "[file join $input_dir link_test_engine.sv]",
                            "[file join $input_dir link_test_engine.sv] [file join $input_dir kr260_sample_clock.sv]")
        text = replace_once(text, "proc build {} {",
                            "source [file join $input_dir bench_phase.tcl]\n\nproc build {} {")
        text = replace_once(text, '    set_property generic "QUARTER_CYCLES=$quarter_cycles" [current_fileset]',
                            '    set_property generic "QUARTER_CYCLES=$quarter_cycles" [current_fileset]\n'
                            '    set_property verilog_define {HOST_PHASE_SWEEP} [current_fileset]')
    gate = '''    foreach delay {max min} {
        set paths [get_timing_paths -delay_type $delay -max_paths 1 -quiet]
        if {![llength $paths] || [get_property SLACK $paths] < 0} {
            error "Internal $delay timing failed; prototype bitstream withheld"
        }
    }
    write_debug_probes -force [file join $output_dir host-test.ltx]
    write_bitstream -force [file join $output_dir host-test.bit]
'''
    text = replace_once(text, "    status IMPLEMENTED_UNQUALIFIED_IO_TIMING", gate + "    status IMPLEMENTED_UNQUALIFIED_IO_TIMING")
    return "# Derived by prototype.py from the audited host recipe. No device programming.\n" + text


def stage_host(directory, phase_sweep=False):
    target = directory / "input"
    if target.exists():
        raise ValueError("Use a fresh output directory")
    subprocess.run([sys.executable, "-B", str(ROOT / "hardware/targets/kr260-host/kr260_prepare.py"),
                    "--output", str(target)], check=True)
    manifest = json.loads((target / "prepare-manifest.json").read_text())
    manifest["status"] = "PREPARING"
    (target / "prepare-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (target / "kr260_timing_top.sv").unlink()
    for name in ("link_test_engine.sv", "kr260_link_test_top.sv"):
        (target / name).write_bytes((ROOT / "hardware/targets/kr260-host/rtl" / name).read_bytes())
    if phase_sweep:
        (target / "kr260_sample_clock.sv").write_bytes((ROOT / "hardware/targets/kr260-host/rtl/kr260_sample_clock.sv").read_bytes())
        (target / "bench_phase.tcl").write_bytes((ROOT / "hardware/targets/kr260-host/bench_phase.tcl").read_bytes())
    (target / "kr260.tcl").write_text(host_recipe(phase_sweep))
    sources = HOST_SOURCES | (PHASE_SOURCES if phase_sweep else set())
    staged = HOST_STAGED | (PHASE_STAGED if phase_sweep else set())
    manifest.update(status="PREPARED_PHYSICAL_IO_ONLY",
                    phase_sweep=phase_sweep,
                    sources={name: sha(ROOT / name) for name in sorted(sources)},
                    generated={name: sha(target / name) for name in sorted(staged)},
                    scope="Supervised CRC write/readback exerciser; VIO defaults hold reset and disable buffers",
                    limitations=["Runtime PS clock must be 100 MHz.",
                                 "External link timing remains a prototype acceptance item.",
                                 "No board is programmed by preparation or review."])
    (target / "prepare-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(target)


def audit_host(directory, quarter):
    # Reuse all source, VM-copy, 54-pin, min/max, sampler and route checks.
    # These inventories describe this separate top; the old review is untouched.
    (directory / "review.json").write_text('{"status":"REVIEW_INCOMPLETE"}\n')
    manifest = json.loads((directory / "input/prepare-manifest.json").read_text())
    phase_sweep = manifest.get("phase_sweep", False)
    review.SOURCE_NAMES = HOST_SOURCES | (PHASE_SOURCES if phase_sweep else set())
    review.STAGED_NAMES = HOST_STAGED | (PHASE_STAGED if phase_sweep else set())
    options = {}
    if phase_sweep:
        import bench_review
        options = bench_review.arguments(directory)
    result = review.review(directory, quarter, **options)
    binaries = [directory / name for name in ("host-test.bit", "host-test.ltx")]
    if any(not p.is_file() or p.stat().st_size < 100 for p in binaries):
        raise ValueError("Missing/empty programming artifact")
    result.update(status="PROTOTYPE_TEST_IMAGE_BUILT_NOT_BENCH_VALIDATED", programmed=False,
                  phase_sweep=phase_sweep,
                  test_engine="CRC-protected INFO then repeated 256-byte WRITE/READ/compare; optional V2 RUN COPY",
                  programming_artifacts={p.name: {"bytes": p.stat().st_size, "sha256": sha(p)} for p in binaries},
                  prototype_reviewer_sha256=sha(__file__),
                  limitations=["Internal timing and physical pins verified; external link bounds remain conditional.",
                               "Runtime PS firmware must enable a verified 100 MHz PL clock.",
                               "VIO defaults keep buffers disabled and reset asserted; follow the bench sequence.",
                               "The generated image has not been programmed or tested on assembled hardware."])
    (directory / "review.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("status", "nominal_link_mhz", "internal_setup_slack_ns",
                                           "internal_hold_slack_ns", "fully_routed_nets")}, indent=2))


def pack_module(directory, packer, unpacker, implementation_review):
    summary = json.loads((directory / "summary.json").read_text())
    design = summary.get("design")
    if summary["status"] != "IMPLEMENTED_SETUP_ESTIMATE_ONLY" or design != "fp32":
        raise ValueError("Expected successful Rev 3 FP32 implementation")
    if any(sha(ROOT / name) != digest for name, digest in summary["sources"].items()):
        raise ValueError("Module sources changed since implementation")
    config = directory / "25mhz/design.config"
    if implementation_review is None:
        raise ValueError("Supply --implementation-review binding the audited design.config")
    evidence = json.loads(implementation_review.read_text())
    if (evidence.get("status") != "IMPLEMENTATION_AUDITED_NOT_EXTERNAL_TIMING_QUALIFIED"
            or evidence.get("design") != design
            or not all(evidence.get(key) is True for key in
                       ("physical_pin_map_matches", "programmed_io_settings_match", "current_rtl_and_lpf_match"))):
        raise ValueError("Implementation review does not approve this image and its pin/settings checks")
    records = evidence["source_sha256"]
    if any(sha(ROOT / name) != digest for name, digest in records.items()):
        raise ValueError("Implementation-review input has changed")
    configs = [(name, digest) for name, digest in records.items() if name.endswith('/25mhz/design.config')]
    if len(configs) != 1 or sha(config) != configs[0][1]:
        raise ValueError("Configuration differs from the audited implementation")
    image_name = "profile2-rev3"
    bit, svf = directory / f"{image_name}.bit", directory / f"{image_name}.svf"
    if bit.exists() or svf.exists():
        raise ValueError("Refusing to replace an existing module image")
    env = dict(os.environ)
    env.setdefault("YOWASP_CACHE_DIR", str(ROOT / "build/fpga/yowasp-cache"))
    command = [str(packer), str(config), str(bit), "--svf", str(svf)]
    with (directory / "pack.log").open("w") as log:
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
    unpacked = directory / "unpacked.config"
    with (directory / "unpack.log").open("w") as log:
        subprocess.run([str(unpacker), str(bit), str(unpacked)], env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=120)
    # Decoding can reorder arcs and expand tile groups. A byte-exact repack
    # verifies the complete programmed bit pattern, including initialized RAM.
    roundtrip = directory / "roundtrip.bit"
    with (directory / "roundtrip.log").open("w") as log:
        subprocess.run([str(packer), str(unpacked), str(roundtrip)], env=env,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
    if bit.read_bytes() != roundtrip.read_bytes():
        raise ValueError("Module bitstream failed decode/repack equivalence")
    result = {"status": "PACKED_DECODE_ROUNDTRIP_VERIFIED_NOT_BENCH_VALIDATED", "programmed": False,
              "design": design, "layout_profile": 2, "revision": 3,
              "bit_exact_after_decode_repack": True, "packer_script_sha256": sha(__file__),
              "implementation_review": str(implementation_review),
              "implementation_review_sha256": sha(implementation_review),
              "audited_config": configs[0][0], "audited_config_sha256": configs[0][1],
              "command": command, "implementation_sha256": sha(directory / "summary.json"),
              "sources": summary["sources"], "artifacts": {
                  str(p.relative_to(directory)): {"bytes": p.stat().st_size, "sha256": sha(p)}
                  for p in (config, bit, svf, unpacked, roundtrip)}}
    (directory / "pack-review.json").write_text(json.dumps(result, indent=2) + "\n")
    print(bit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-host", "review-host", "pack-module"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--quarter-cycles", type=int, choices=(1, 25), default=1)
    parser.add_argument("--phase-sweep", action="store_true", help="Stage the bounded +3...+7 ns return-phase bench image")
    parser.add_argument("--packer", type=Path, default=ROOT / "build/fpga/ecp5-tools/bin/yowasp-ecppack")
    parser.add_argument("--unpacker", type=Path, default=ROOT / "build/fpga/ecp5-tools/bin/yowasp-ecpunpack")
    parser.add_argument("--implementation-review", type=Path, help="Required when packing: source-hashed review binding design.config")
    args = parser.parse_args()
    directory = args.directory.resolve()
    if args.action == "prepare-host": stage_host(directory, args.phase_sweep)
    elif args.action == "review-host": audit_host(directory, args.quarter_cycles)
    else: pack_module(directory, args.packer.resolve(), args.unpacker.resolve(),
                      args.implementation_review.resolve() if args.implementation_review else None)


if __name__ == "__main__":
    main()
