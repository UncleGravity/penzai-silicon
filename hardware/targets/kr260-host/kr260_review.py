#!/usr/bin/env python3
"""Audit completed KR260 implementation reports without running Vivado."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re

from kr260_prepare import assignments, EXPECTED_PORTS, PIN_SOURCE, WIRING

ROOT = Path(__file__).resolve().parents[3]
FORWARD = {f"h2c_data[{i}]" for i in range(32)} | {"h2c_valid", "c2h_ready"}
RETURNS = {f"c2h_data[{i}]" for i in range(8)} | {"c2h_valid", "h2c_ready"}
SOURCE_NAMES = {
    "hardware/targets/kr260-host/pins/interface.json", "hardware/targets/kr260-host/pins/kr260-pins.json",
    "hardware/targets/kr260-host/pins/kr260-source-manifest.json", "hardware/targets/kr260-host/rtl/stream_link_host.sv",
    "hardware/targets/kr260-host/rtl/kr260_timing_top.sv", "hardware/targets/kr260-host/kr260.tcl", "hardware/targets/kr260-host/kr260_prepare.py",
}
STAGED_NAMES = {"stream_link_host.sv", "kr260_timing_top.sv", "kr260.tcl", "pins.xdc", "expected-ports.tsv"}
REPORT_NAMES = {
    "status.txt", "vivado.log", "synth-run-used.tcl", "vm-copy-hashes.json",
    "clocks.rpt", "timer-settings.rpt", "extra-verification.rpt", "io.rpt", "route.rpt",
    "timing.rpt", "drc.rpt", "bus-skew.rpt", "datasheet.rpt", "utilization.rpt",
    "host.ibs", "implemented.xdc", "routed.dcp",
    "sampler-cells.tsv", "sampler-internal-max.rpt", "sampler-internal-min.rpt",
    "sampler-controls-max.rpt", "sampler-controls-min.rpt", "ps-clock-config.tsv",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def match(pattern, text):
    found = re.search(pattern, text, re.MULTILINE)
    require(found is not None, f"Missing report evidence: {pattern}")
    return found


def datasheet(text, return_clock="clk_pl_0"):
    def rows(section, wanted, clock="clk_pl_0"):
        result = []
        for line in section.splitlines():
            parts = [part.strip() for part in line.split("|")]
            if len(parts) < 9 or parts[0] != clock or parts[1] not in wanted:
                continue
            upper, lower = float(parts[4].split()[0]), float(parts[6].split()[0])
            require(all(math.isfinite(value) for value in (upper, lower)), "Nonfinite datasheet value")
            require(parts[5] == parts[7] and parts[5] in {"FAST", "SLOW"}, "Unexpected timing corner")
            edges = [match(r"^-?[\d.]+\s+\(([rf])\)$", parts[i])[1] for i in (4, 6)]
            require(edges[0] == edges[1], "Setup/hold or output bounds use different clock edges")
            result.append({"port": parts[1], "max_or_setup_ns": upper,
                           "min_or_hold_ns": lower, "corner": parts[5],
                           "edge": {"r": "rise", "f": "fall"}[edges[0]]})
        keys = [(row["port"], row["corner"]) for row in result]
        require(len(keys) == 2 * len(wanted) and set(keys) == {
            (name, corner) for name in wanted for corner in ("FAST", "SLOW")}, "Incomplete datasheet ports/corners")
        return result

    inputs = text.split("Input Ports Setup/Hold", 1)[1].split("Output Ports Clock-to-out", 1)[0]
    outputs = text.split("Output Ports Clock-to-out", 1)[1].split("Setup between Clocks", 1)[0]
    forward, returns, clock = rows(outputs, FORWARD), rows(inputs, RETURNS, return_clock), rows(outputs, {"link_clk"})
    require(all(row["min_or_hold_ns"] <= row["max_or_setup_ns"] for row in forward + clock),
            "Reversed clock-to-output timing interval")
    return {
        "envelope_ns": {
            "stream_forward_effective_min_max": [min(r["min_or_hold_ns"] for r in forward),
                                                  max(r["max_or_setup_ns"] for r in forward)],
            "forwarded_clock_effective_min_max": [min(r["min_or_hold_ns"] for r in clock),
                                                   max(r["max_or_setup_ns"] for r in clock)],
            "stream_return_effective_setup_max": max(r["max_or_setup_ns"] for r in returns),
            "stream_return_effective_hold_max": max(r["min_or_hold_ns"] for r in returns),
        },
        "forward_ports_by_corner": forward, "return_ports_by_corner": returns,
        "forwarded_clock_by_corner": clock,
    }


def return_sampler(directory, data):
    """Prove the capture boundary before attaching its offset to a timing report."""
    expected = {f"bridge/sampled_c2h_data_reg[{i}]" for i in range(8)} | {
        "bridge/sampled_h2c_ready_reg", "bridge/sampled_c2h_valid_reg"}
    with (directory / "sampler-cells.tsv").open(encoding="utf-8-sig") as stream:
        cells = list(csv.DictReader(stream, delimiter="\t"))
    require(len(cells) == 10 and {r["name"] for r in cells} == expected, "Incomplete sampler register inventory")
    for cell in cells:
        require(cell["ref_name"] in {"FDCE", "FDRE"} and cell["is_c_inverted"].lower() in {"1", "true", "1'b1"},
                "Sampler is not an inverted-clock flip-flop")
        require(cell["clock_pin"] == cell["name"] + "/C" and cell["clock_net"], "Invalid sampler clock pin/net")
    require(all(r["edge"] == "fall" for r in data["return_ports_by_corner"]), "Return port is not falling-edge captured")
    require(all(r["edge"] == "rise" for r in data["forward_ports_by_corner"] + data["forwarded_clock_by_corner"]),
            "Forward output/clock launch edge changed")
    reports = {}
    for kind in ("internal", "controls"):
        for delay in ("max", "min"):
            name = f"sampler-{kind}-{delay}.rpt"
            text = (directory / name).read_text(encoding="utf-8-sig")
            paths = []
            for block in re.split(r"(?=Slack \()", text)[1:]:
                slack = float(match(r"^Slack \(MET\)\s*:\s*(-?[\d.]+)ns", block)[1])
                require(math.isfinite(slack) and slack >= 0, "Sampler timing violation")
                source = match(r"^\s*Source:\s*(\S+)", block)[1]
                destination = match(r"^\s*Destination:\s*(\S+)", block)[1]
                path_type = match(r"^\s*Path Type:\s*(.+)", block)[1]
                require(("Max" if delay == "max" else "Min") in path_type, "Wrong sampler analysis type")
                # Recovery/removal descriptions can say rising-edge generically;
                # use the evaluated requirement and verified cell inversion.
                relation = match(r"^\s*Requirement:\s*(-?[\d.]+)ns\s+\(clk_pl_0 (rise|fall)@([\d.]+)ns - clk_pl_0 (rise|fall)@([\d.]+)ns\)", block)
                requirement = float(relation[1])
                edges = (relation[2], relation[4])
                require(edges == (("rise", "fall") if kind == "internal" else ("fall", "rise"))
                        and abs(requirement) == 5.0
                        and abs(float(relation[3]) - float(relation[5]) - requirement) < 1e-6,
                        "Sampler path is not an opposite-edge half-cycle requirement")
                endpoint = (source if kind == "internal" else destination).rsplit("/", 1)[0]
                require(endpoint in expected, "Timing path is outside sampler register set")
                duty = float(match(r"Duty Cycle Distortion\s+\(DCD\):\s*([\d.]+)ns", block)[1])
                require(math.isfinite(duty) and 0 <= duty <= 0.2, "External phase guard is smaller than clock duty distortion")
                paths.append({"source": source, "destination": destination, "slack_ns": slack,
                              "requirement_ns": requirement, "duty_distortion_ns": duty})
            require(paths, "No sampler timing paths: " + name)
            reports[name] = {"path_count": len(paths), "worst_slack_ns": min(p["slack_ns"] for p in paths)}
    return ({"sample_offset_ns": 5.0, "external_phase_guard_ns": 0.2,
             "capture_edge": "fall", "forwarded_clock_edge": "rise", "ports": sorted(RETURNS), "verified": True},
            {"cells": cells, "reports": reports})


def review(directory, quarter, *, extra_reports=(), datasheet_parser=datasheet,
           sampler_auditor=return_sampler, clock_verifier=None):
    files = [directory / name for name in sorted(REPORT_NAMES | set(extra_reports))]
    files += [directory / "input" / name for name in sorted(STAGED_NAMES | {"prepare-manifest.json"})]
    require(all(path.stat().st_size > 0 for path in files), "A required artifact is empty")
    before = {str(path.relative_to(directory)): sha(path) for path in files}
    read = lambda name: (directory / name).read_text(encoding="utf-8-sig")
    require(read("status.txt").strip() == "IMPLEMENTED_UNQUALIFIED_IO_TIMING", "Implementation is not complete")
    manifest = json.loads(read("input/prepare-manifest.json"))
    require(manifest["status"] == "PREPARED_PHYSICAL_IO_ONLY", "Inputs were not prepared successfully")
    require(set(manifest["sources"]) == SOURCE_NAMES and set(manifest["generated"]) == STAGED_NAMES,
            "Incomplete source/stage hash inventory")
    source_audit = {name: sha(ROOT / name) for name in sorted(SOURCE_NAMES)}
    require(source_audit == manifest["sources"], "Current source hashes differ from staged build")
    require(all(before["input/" + name] == digest for name, digest in manifest["generated"].items()),
            "Staged input hashes differ from preparation manifest")
    vm_hashes = json.loads(read("vm-copy-hashes.json"))
    require(vm_hashes == manifest["generated"], "VM input copy hashes differ from staged build")
    ports = assignments(json.loads(WIRING.read_text()), json.loads(PIN_SOURCE.read_text()))
    require(manifest["ports"] == ports and manifest["port_count"] == 54, "Manifest pin map differs from maintained wiring")

    recipe, log = read("synth-run-used.tcl"), read("vivado.log")
    require(re.search(rf'set_property generic\s+["{{]?QUARTER_CYCLES={quarter}["}}]?\s+\[current_fileset\]', recipe),
            "Synthesis recipe has the wrong divider")
    bound = re.findall(r"Parameter QUARTER_CYCLES bound to:\s*(\d+)", log)
    require(bound and set(bound) == {str(quarter)}, "Synthesis log divider is missing or inconsistent")
    require(re.search(r"^ALL_54_PINS_VERIFIED$", log, re.MULTILINE), "Vivado did not verify the full pin map")
    require(not re.search(r"^ERROR:", log, re.MULTILINE), "Vivado log contains errors")
    ps_mhz = float(match(r"^PS_ACTUAL_CLOCK_MHZ=([\d.]+)", log)[1])
    require(math.isfinite(ps_mhz) and abs(ps_mhz - 100) <= 0.01, "Unexpected PS clock configuration")
    timer = read("timer-settings.rpt")
    for label in ("Disable Flight Delays", "Ignore I/O Paths"):
        match(label + r"\s*:\s*No", timer)
    require(all(re.search(rf"{corner}\s+Yes\s+Yes", timer) for corner in ("Slow", "Fast")),
            "Both timing corners must include min and max analysis")
    clocks = read("clocks.rpt")
    match(r"\| Device\s*:\s*xck26-sfvc784\s*$", clocks)
    match(r"\| Speed File\s*:\s*-2LV\s", clocks)
    match(r"\| Design State\s*:\s*Routed\s*$", clocks)
    require(float(match(r"^clk_pl_0\s+([\d.]+)", clocks)[1]) == 10.0, "System timing clock is not 10 ns")
    verification = read("extra-verification.rpt").strip()
    if clock_verifier is None:
        require(re.fullmatch(r"PASS: [1-9]\d* bridge register clock pins use clk_pl_0 at 10 ns; if_power_good_n PULLTYPE=PULLUP",
                             verification), "Bridge clocks or power-good pull-up verification failed")
    else:
        clock_verifier(directory, verification)

    actual = {}
    for line in read("io.rpt").splitlines():
        fields = [field.strip() for field in line.split("|")]
        if len(fields) > 15 and fields[5] in {"INPUT", "OUTPUT", "INOUT"}:
            require(fields[2] not in actual, "Duplicate implemented I/O name")
            actual[fields[2]] = fields
    require(set(actual) == EXPECTED_PORTS, "Implemented interface does not have exactly the expected 54 ports")
    for wanted in ports:
        got = actual[wanted["port"]]
        require(got[1] == wanted["package_pin"] and int(got[7]) == wanted["bank"]
                and got[5] == wanted["direction"].upper() and got[6] == "LVCMOS33", f"Pin mismatch: {wanted['port']}")
        if wanted["direction"] == "output":
            require(got[8] == "4" and got[10] == "SLOW", f"Drive/slew mismatch: {wanted['port']}")
        require(got[15] == ("PULLUP" if wanted["pullup"] else ""), f"Pull setting mismatch: {wanted['port']}")

    timing = read("timing.rpt")
    section = timing.split("Design Timing Summary", 1)[1].split("Clock Summary", 1)[0]
    numeric_rows = [list(map(float, line.split())) for line in section.splitlines()
                    if re.fullmatch(r"\s*(?:-?\d+(?:\.\d+)?\s+){11}-?\d+(?:\.\d+)?\s*", line)]
    require(len(numeric_rows) == 1, "Missing or ambiguous internal timing summary")
    values = numeric_rows[0]
    require(all(math.isfinite(v) for v in values) and all(values[i] >= 0 for i in (0, 4, 8))
            and all(values[i] == 0 for i in (1, 2, 5, 6, 9, 10)), "Internal setup/hold/pulse-width violations")
    for check in ("no_clock", "constant_clock", "unconstrained_internal_endpoints", "multiple_clock", "generated_clocks", "loops", "latch_loops"):
        require(int(match(rf"checking {check} \((\d+)\)", timing)[1]) == 0, f"Timing check failed: {check}")
    skew = [float(value) for value in re.findall(r"Slack \(MET\)\s*:\s*([\d.]+)ns", read("bus-skew.rpt"))]
    require(len(skew) == 4 and all(math.isfinite(v) and v >= 0 for v in skew)
            and "VIOLATED" not in read("bus-skew.rpt"), "Debug bus-skew checks failed")
    route = read("route.rpt")
    routable = int(match(r"# of routable nets\.*\s*:\s*(\d+)", route)[1])
    routed = int(match(r"# of fully routed nets\.*\s*:\s*(\d+)", route)[1])
    errors = int(match(r"# of nets with routing errors\.*\s*:\s*(\d+)", route)[1])
    require(routable > 0 and routable == routed and errors == 0, "Design is not fully routed without errors")
    drc = read("drc.rpt")
    require("REPORT SUMMARY" in drc and not re.search(r"\|\s*(?:Error|Critical Warning)\s*\|", drc), "DRC errors remain")
    data = datasheet_parser(read("datasheet.rpt"))
    sampling, sampler_evidence = sampler_auditor(directory, data)
    require(source_audit == {name: sha(ROOT / name) for name in SOURCE_NAMES}
            and before == {str(path.relative_to(directory)): sha(path) for path in files}, "Inputs/reports changed during review")
    return {
        "status": "INTERNAL_IMPLEMENTATION_VERIFIED_EXTERNAL_LINK_UNQUALIFIED",
        "quarter_cycles": quarter, "nominal_link_mhz": 25 / quarter,
        "tool": match(r"\| Tool Version\s*:\s*(.+)", clocks)[1].strip(),
        "part": "xck26-sfvc784-2LV-c", "all_54_ports_verified": True,
        "ps_config_actual_mhz": ps_mhz, "timer_period_ns": 10.0,
        "bridge_clock_and_pg_check": verification, "package_flight_enabled": True,
        "fast_and_slow_min_max_enabled": True, "debug_bus_skew_slack_ns": skew,
        "internal_setup_slack_ns": values[0], "internal_hold_slack_ns": values[4],
        "pulse_width_slack_ns": values[8], "fully_routed_nets": routed,
        "unconstrained_input_ports": int(match(r"checking no_input_delay \((\d+)\)", timing)[1]),
        "unconstrained_output_ports": int(match(r"checking no_output_delay \((\d+)\)", timing)[1]),
        "drc_warning_rows": [line.strip() for line in drc.splitlines() if "| Warning " in line],
        "datasheet": data, "source_sha256": source_audit, "staged_sha256": manifest["generated"],
        "return_sampling": sampling, "sampler_verification": sampler_evidence,
        "vm_input_copy_sha256": vm_hashes, "artifacts_sha256": before,
        "reviewer_sha256": sha(Path(__file__)),
        "limitations": [
            "External I/O timing, load and input slew remain unqualified; internal success does not close the board link.",
            "Datasheet bounds include package flight and effective clock uncertainty; do not count those terms twice.",
            "External return calculations additionally reserve 0.2 ns for the opposite-edge phase; internal Vivado paths already include duty distortion.",
            "These min/max bounds belong to this placement and fixture; combining independent extrema is a screening calculation.",
            "Runtime firmware must configure the PS clock; the VIO fixture is not a transaction-safe software interface.",
            "No programming bitstream is generated or loaded by this review.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--quarter-cycles", type=int, required=True)
    args = parser.parse_args()
    if not args.directory.is_dir():
        parser.error("Use an existing report directory")
    directory = args.directory.resolve()
    summary, note = directory / "review.json", directory / "review.md"
    summary.write_text('{"status": "RUNNING"}\n')
    note.write_text("Implementation review is incomplete.\n")
    try:
        require(args.quarter_cycles >= 1, "Quarter-cycle count must be positive")
        report = review(directory, args.quarter_cycles)
    except (Exception, KeyboardInterrupt) as error:
        message = str(error) or type(error).__name__
        summary.write_text(json.dumps({"status": "FAILED", "error": message}, indent=2) + "\n")
        note.write_text(f"Implementation review failed: {message}\n")
        parser.exit(1, f"KR260 review failed: {message}\n")
    summary.write_text(json.dumps(report, indent=2) + "\n")
    note.write_text(
        f"# KR260 Q={args.quarter_cycles} implementation review\n\n"
        "Internal implementation checks pass. External link timing remains unqualified.\n\n"
        f"Setup/hold slack: {report['internal_setup_slack_ns']:+.3f}/{report['internal_hold_slack_ns']:+.3f} ns. "
        f"All 54 pins/settings verified; {report['fully_routed_nets']} routable nets fully routed. "
        "The bridge uses a 10 ns clock; debug bus-skew checks pass and DRC has no errors.\n\n"
        "Current sources, staged files and VM input-copy hashes match. See review.json for "
        "artifact hashes, per-port effective timing, retained warnings and limitations. "
        f"{report['unconstrained_input_ports']} inputs and {report['unconstrained_output_ports']} outputs "
        "still lack external timing constraints. No device was programmed.\n")
    print(summary)


if __name__ == "__main__":
    main()
