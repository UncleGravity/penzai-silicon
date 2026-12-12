#!/usr/bin/env python3
"""Implement a selected image on its ECP5 pins; no board timing signoff."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
COMMON_SOURCES = ("hardware/targets/gf180-asic/rtl/chip_core.sv",
                  "hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv")
FP32_SOURCES = (
    "hardware/ip/accelerator/core/fp32_weight_unpack.sv",
    "hardware/ip/accelerator/core/fp32_block_scaler.sv",
    "hardware/ip/accelerator/core/fp32_epilogue.sv",
    "hardware/ip/accelerator/core/fp32_matmul_engine.sv",
    "hardware/ip/accelerator/core/fp32_memory_controller.sv",
    "hardware/ip/accelerator/platform/link_frontend.sv",
    "hardware/ip/accelerator/platform/fp32_bank_arbiter.sv",
    "hardware/ip/accelerator/platform/matmul_scratchpad.sv",
    "hardware/ip/accelerator/platform/fp32_matmul_endpoint.sv",
)
IMAGE_SOURCES = {
    "fp32": FP32_SOURCES,
}
LPF = ROOT / "hardware/targets/ecp5-accelerator/constraints/ecp5u25-cabga256-draft.lpf"


def run(command, log):
    with log.open("w") as output:
        result = subprocess.run(command, cwd=ROOT, stdout=output,
                                stderr=subprocess.STDOUT, timeout=300)
    if result.returncode:
        raise RuntimeError(f"Exit {result.returncode}; see {log}")


def quote(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def source_hashes(image):
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in [*(ROOT / name for name in IMAGE_SOURCES[image] + COMMON_SOURCES),
                         LPF, Path(__file__).resolve()]}


def implementation_hashes(directory):
    return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            for name in ("design.config", "implemented.json", "timing.json")}


def timing_estimates(timing):
    """Preserve internal model arrivals without calling them package-pin bounds."""
    paths = []
    for entry in timing["critical_paths"]:
        path = entry["path"]
        paths.append({"from": entry["from"], "to": entry["to"],
                      "delay_ns": sum(segment["delay"] for segment in path),
                      "start": path[0]["from"], "end": path[-1]["to"]})
    outputs = []
    return_ports = {"h2c_ready", "c2h_valid", "irq"} | {f"c2h_data[{i}]" for i in range(8)}
    for net in timing["detailed_net_timings"]:
        for endpoint in net["endpoints"]:
            port = endpoint["cell"].removesuffix("$tr_io")
            if port in return_ports and endpoint["event"] == "<async>":
                lower, upper = endpoint["delay"]
                if not all(math.isfinite(value) for value in (lower, upper)) or lower > upper:
                    raise RuntimeError(f"Invalid internal arrival range for {port}")
                outputs.append({"port": port, "internal_io_pin": endpoint["port"],
                                "launch_clock": net["event"],
                                "modeled_arrival_min_ns": lower, "modeled_arrival_max_ns": upper})
    if {entry["port"] for entry in outputs if entry["internal_io_pin"] == "I"} != return_ports:
        raise RuntimeError("Missing active return-pin timing estimates")
    return {"scope": "Internal modeled arrivals; physical I/O-buffer/package arcs excluded; not setup/hold signoff",
            "critical_paths": paths, "return_endpoints": outputs}


def build(args, output, report):
    yosys, nextpnr = [args.yosys], [args.nextpnr]
    run(yosys + ["-V"], output / "yosys-version.txt")
    run(nextpnr + ["--version"], output / "nextpnr-version.txt")
    synthesis = output / "synth.json"
    sources = [ROOT / name for name in IMAGE_SOURCES[args.design] + COMMON_SOURCES]
    defines = ["BEHAVIORAL_SRAM", "SYNCHRONOUS_STATE_RESET", "MATMUL_SINGLE_LOAD_INGRESS"]
    commands = ("read_verilog -sv " + " ".join(f"-D {name}" for name in defines)
                + " " + " ".join(map(quote, sources))
                + "; hierarchy -check -top ecp5_stream_top; "
                + "synth_ecp5 -top ecp5_stream_top -json " + quote(synthesis)
                + "; check -assert; stat")
    run(yosys + ["-Q", "-T", "-p", commands], output / "synth.log")
    design = json.loads(synthesis.read_text())["modules"]["ecp5_stream_top"]
    cells = {}
    for cell in design["cells"].values():
        cells[cell["type"]] = cells.get(cell["type"], 0) + 1
    if cells.get("DP16KD", 0) < 8:
        raise RuntimeError(f"Expected >= 8 inferred SRAM blocks for 16 KiB scratchpad; got {cells.get('DP16KD', 0)}")
    report.update({
        "scope": "Open-source implemented internal setup estimate; not external min/max timing closure",
        "device": "LFE5U-25F-7BG256I", "package": "CABGA256", "speed_grade": 7,
        "design": args.design, "defines": defines,
        "tools": {name: (output / f"{name}-version.txt").read_text().strip()
                  for name in ("yosys", "nextpnr")},
        "synthesis_cells": cells, "runs": [],
        "limitations": [
            "External input/output min/max delays, package/board/cable models and drive/slew are unqualified.",
            "No vendor min-delay/hold signoff; nextpnr setup estimates do not establish link reliability.",
            "Reserved SPI and return clock stay inactive; no SPI logic or clock-domain crossing is implemented.",
            "No programming bitstream is generated or loaded; motherboard behavior is outside this build.",
        ],
    })
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    for frequency in args.mhz:
        directory = output / f"{frequency:g}mhz"
        directory.mkdir(exist_ok=True)
        constraints = re.sub(r'^FREQUENCY PORT .*\n', '', LPF.read_text(), flags=re.MULTILINE)
        constraints += f'FREQUENCY PORT "link_clk" {frequency:.6f} MHz;\n'
        lpf = directory / "pins.lpf"
        lpf.write_text(constraints)
        command = nextpnr + [
            "--25k", "--package", "CABGA256", "--speed", "7", "--seed", "1",
            "--json", str(synthesis), "--lpf", str(lpf), "--freq", str(frequency),
            "--textcfg", str(directory / "design.config"),
            "--write", str(directory / "implemented.json"),
            "--report", str(directory / "timing.json"), "--detailed-timing-report",
        ]
        run(command, directory / "implementation.log")
        outputs = implementation_hashes(directory)
        implemented = json.loads((directory / "implemented.json").read_text())["modules"]["top"]
        placed_pins = {name.removesuffix("$tr_io"): cell["attributes"].get("LOC")
                       for name, cell in implemented["cells"].items()
                       if cell["type"] == "TRELLIS_IO"}
        expected_pins = dict(re.findall(r'LOCATE COMP "([^"]+)" SITE "([^"]+)";', constraints))
        if len(expected_pins) != 52 or placed_pins != expected_pins:
            raise RuntimeError(f"Implemented pins differ from the 52-pin LPF: {directory}")
        timing = json.loads((directory / "timing.json").read_text())
        fmax = timing.get("fmax", {})
        clock = "$glbnet$link_clk$TRELLIS_IO_IN"
        if set(fmax) != {clock}:
            raise RuntimeError(f"Missing or unexpected timing clocks: {list(fmax)}")
        achieved, constraint = float(fmax[clock]["achieved"]), float(fmax[clock]["constraint"])
        if (not all(math.isfinite(value) and value > 0 for value in (achieved, constraint))
                or not math.isclose(constraint, frequency, rel_tol=1e-6, abs_tol=1e-9)
                or achieved + 1e-6 < frequency):
            raise RuntimeError(f"Unmet or invalid {frequency:g} MHz timing report: {fmax}")
        log = (directory / "implementation.log").read_text()
        report["runs"].append({
            "frequency_mhz": frequency, "status": "IMPLEMENTED_SETUP_ESTIMATE_ONLY",
            "all_52_pins_match_lpf": True,
            "command": command, "fmax": fmax, "outputs": outputs,
            "internal_timing_estimates": timing_estimates(timing),
            "warnings": [line for line in log.splitlines() if "Warning:" in line],
        })
        (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        print(f"Implemented {frequency:g} MHz; external timing remains unqualified.")
    if source_hashes(args.design) != report["sources"]:
        raise RuntimeError("Source files changed during implementation; rerun with stable sources")
    report["status"] = "IMPLEMENTED_SETUP_ESTIMATE_ONLY"
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(output / "summary.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", choices=tuple(IMAGE_SOURCES), default="fp32")
    parser.add_argument("--yosys", default="yosys", help="Yosys executable")
    parser.add_argument("--nextpnr", default="nextpnr-ecp5", help="nextpnr-ecp5 executable")
    parser.add_argument("--mhz", type=float, nargs="+", default=[1.0, 25.0])
    parser.add_argument("--output", type=Path, help="Default: build/fpga/ecp5-fp32")
    args = parser.parse_args()
    if any(not math.isfinite(frequency) or frequency <= 0 for frequency in args.mhz):
        parser.error("Clock frequencies must be finite and positive")
    output = (args.output or ROOT / "build/fpga" / f"ecp5-{args.design}").resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("Use a fresh ECP5 output directory to preserve the previous implementation and audit")
    output.mkdir(parents=True, exist_ok=True)
    # Invalidate an older success before invoking any tool that could fail.
    report = {"status": "RUNNING", "design": args.design, "sources": source_hashes(args.design)}
    summary = output / "summary.json"
    summary.write_text(json.dumps(report, indent=2) + "\n")
    try:
        build(args, output, report)
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="FAILED", error=str(error) or type(error).__name__)
        summary.write_text(json.dumps(report, indent=2) + "\n")
        parser.exit(1, f"FPGA implementation failed: {report['error']}\n")


if __name__ == "__main__":
    main()
