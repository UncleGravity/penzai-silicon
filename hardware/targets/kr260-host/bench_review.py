"""Strict supplementary audit for the bounded return-phase bench image."""

import csv
import math
import re

import kr260_review as base

PHASES = {"native": 0.0, "early": -2.0, "nominal": 0.0, "late": 2.0}
EXTRA_REPORTS = {"phase-config.tsv", "phase-timing.tsv"} | {
    f"phase-{phase}-{kind}-{delay}.rpt"
    for phase in PHASES for kind in ("internal", "controls") for delay in ("max", "min")
} | {f"phase-{phase}-summary.rpt" for phase in PHASES}


def phase_penalty(phase, kind, delay):
    adverse = {("early", "controls", "max"), ("early", "internal", "min"),
               ("late", "internal", "max"), ("late", "controls", "min")}
    return 2.0 if (phase, kind, delay) in adverse else 0.0


def native_path_text(text):
    """Zero user uncertainty must reproduce the untouched physical path."""
    text = re.sub(r"^\s*User Uncertainty\s+\(UU\):[^\n]*\n", "", text, flags=re.MULTILINE)
    return text.replace(" + UU", "").strip()


def config(directory):
    with (directory / "phase-config.tsv").open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    result = {row["property"]: row["value"] for row in rows}
    base.require(len(result) == len(rows), "Duplicate phase configuration property")
    for name, expected in {
        "CLKIN1_PERIOD": 10, "DIVCLK_DIVIDE": 1, "CLKFBOUT_MULT_F": 10,
        "CLKOUT0_DIVIDE_F": 10, "CLKOUT0_PHASE": 0, "CLKOUT0_DUTY_CYCLE": .5,
        "sample_registers": 10,
    }.items():
        base.require(float(result[name]) == expected, "Wrong phase configuration: " + name)
    base.require(int(result["base_registers"]) > 0, "Missing base-clock bridge registers")
    base.require(result["CLKOUT0_USE_FINE_PS"].upper() == "TRUE", "Sample output is not fine-phase enabled")
    for name in ["CLKFBOUT_USE_FINE_PS"] + [f"CLKOUT{i}_USE_FINE_PS" for i in range(1, 7)]:
        base.require(result[name].upper() == "FALSE", "Unexpected shifting clock: " + name)
    base.require(result["sample_clock"] != "clk_pl_0", "Sample clock aliases the base clock")
    return result


def clock_verifier(directory, text):
    settings = config(directory)
    expected = (f"PASS: {settings['base_registers']} bridge registers use clk_pl_0; 10 samplers use "
                f"{settings['sample_clock']}; both 10 ns; if_power_good_n PULLTYPE=PULLUP")
    base.require(text == expected, "Bench bridge clock inventory differs from its audited MMCM")


def datasheet(directory, text):
    # Vivado reports generated-clock input requirements against the primary
    # reference clock, with the actual capture clock in the final column.
    sample_clock = config(directory)["sample_clock"]
    inputs = text.split("Input Ports Setup/Hold", 1)[1].split("Output Ports Clock-to-out", 1)[0]
    seen = []
    for line in inputs.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) >= 9 and parts[1] in base.RETURNS:
            base.require(parts[0] == "clk_pl_0" and parts[8] == sample_clock,
                         "Wrong primary/internal clock in bench input datasheet")
            seen.append((parts[1], parts[5]))
    base.require(len(seen) == 20 and set(seen) == {
        (port, corner) for port in base.RETURNS for corner in ("FAST", "SLOW")},
        "Incomplete generated-clock input datasheet")
    result = base.datasheet(text)
    result["return_reference_clock"] = "clk_pl_0"
    result["return_internal_capture_clock"] = sample_clock
    return result


def sampler(directory, data):
    settings = config(directory)
    sample_clock = settings["sample_clock"]
    expected = {f"bridge/sampled_c2h_data_reg[{i}]" for i in range(8)} | {
        "bridge/sampled_h2c_ready_reg", "bridge/sampled_c2h_valid_reg"}
    with (directory / "sampler-cells.tsv").open(encoding="utf-8-sig") as stream:
        cells = list(csv.DictReader(stream, delimiter="\t"))
    base.require(len(cells) == 10 and {row["name"] for row in cells} == expected,
                 "Incomplete bench sampler register inventory")
    for row in cells:
        base.require(row["ref_name"] in {"FDCE", "FDRE"}
                     and row["is_c_inverted"].lower() in {"1", "true", "1'b1"}
                     and row["clock_pin"] == row["name"] + "/C" and row["clock_net"],
                     "Sampler is not a valid falling-edge register")
    base.require(all(row["edge"] == "fall" for row in data["return_ports_by_corner"]),
                 "Bench returns are not falling-edge sampled")
    base.require(all(row["edge"] == "rise" for row in data["forward_ports_by_corner"] + data["forwarded_clock_by_corner"]),
                 "Forward launch clock edge changed")
    with (directory / "phase-timing.tsv").open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    indexed = {(row["phase"], row["kind"], row["delay"]): row for row in rows}
    expected_keys = {(phase, kind, delay) for phase in PHASES
                     for kind in ("internal", "controls") for delay in ("max", "min")}
    base.require(len(rows) == 16 and set(indexed) == expected_keys, "Incomplete phase timing matrix")
    reports = {}
    raw_paths = {}
    for key, row in indexed.items():
        phase, kind, delay = key
        shift = PHASES[phase]
        penalty = phase_penalty(phase, kind, delay)
        base.require(float(row["shift_ns"]) == shift, "Wrong phase sensitivity offset")
        base.require(float(row["extra_uncertainty_ns"]) == penalty, "Wrong conservative phase penalty")
        name = f"phase-{phase}-{kind}-{delay}.rpt"
        text = (directory / name).read_text(encoding="utf-8-sig")
        paths = []
        blocks = re.split(r"(?=Slack \()", text)[1:]
        raw_paths[key] = [native_path_text(block) for block in blocks]
        for block in blocks:
            slack = float(base.match(r"^Slack \(MET\)\s*:\s*(-?[\d.]+)ns", block)[1])
            base.require(math.isfinite(slack) and slack >= 0, "Bench sampler timing violation")
            source = base.match(r"^\s*Source:\s*(\S+)", block)[1]
            destination = base.match(r"^\s*Destination:\s*(\S+)", block)[1]
            endpoint = (source if kind == "internal" else destination).rsplit("/", 1)[0]
            base.require(endpoint in expected, "Phase timing witness is outside the sampler set")
            path_type = base.match(r"^\s*Path Type:\s*(.+)", block)[1]
            base.require(("Max" if delay == "max" else "Min") in path_type, "Wrong phase analysis type")
            # The waveform and inherited physical clock paths stay native;
            # only adverse phase effects become extra required timing margin.
            clocks = (("clk_pl_0", "rise", sample_clock, "fall") if kind == "internal"
                      else (sample_clock, "fall", "clk_pl_0", "rise"))
            relation = base.match(
                r"^\s*Requirement:\s*(-?[\d.]+)ns\s+\(" + re.escape(clocks[0])
                + " " + clocks[1] + r"@([\d.]+)ns - " + re.escape(clocks[2])
                + " " + clocks[3] + r"@([\d.]+)ns\)", block)
            base.require(abs(float(relation[1])) == 5.0, "Phase sampler crossed an accounting edge")
            base.require("clock source latency" not in block
                         and block.count("ps/inst/PS8_i/PLCLK[0]") == 2
                         and "MMCME4_ADV (Prop_MMCM_CLKIN1_CLKOUT0)" in block,
                         "Timing witness lost the native master/MMCM clock path")
            uncertainty = re.search(r"User Uncertainty\s+\(UU\):\s*([\d.]+)ns", block)
            user = float(uncertainty[1]) if uncertainty else 0.0
            base.require(abs(user - penalty) < .001, "Timing witness has the wrong phase penalty")
            automatic = float(base.match(r"Clock Uncertainty:\s*([\d.]+)ns", block)[1]) - user
            base.require(automatic > 0 and "Phase Error" in block and "Discrete Jitter" in block,
                         "Native clock uncertainty was removed")
            paths.append({"source": source, "destination": destination, "slack_ns": slack})
        base.require(len(paths) == int(row["path_count"]) > 0, "Phase path inventory mismatch")
        minimum = min(path["slack_ns"] for path in paths)
        base.require(abs(minimum - float(row["slack_ns"])) <= .0011, "Phase slack differs from Tcl inventory")
        reports[name] = {"shift_ns": shift, "extra_uncertainty_ns": penalty,
                         "path_count": len(paths), "worst_slack_ns": minimum}
    # Zero must reproduce every untouched path, not just the minimum slack.
    # Endpoint reports must reserve the complete adverse shift and never take
    # credit for favorable effects. Native jitter/phase error stay additional.
    for kind in ("internal", "controls"):
        for delay in ("max", "min"):
            nominal = float(indexed["nominal", kind, delay]["slack_ns"])
            base.require(raw_paths["native", kind, delay] == raw_paths["nominal", kind, delay],
                         "Zero phase analysis differs from untouched routed timing")
            for phase in ("early", "late"):
                actual = float(indexed[phase, kind, delay]["slack_ns"])
                base.require(abs(actual - (nominal - phase_penalty(phase, kind, delay))) < .002,
                             "Related-clock slack did not reserve the adverse phase shift")
    return ({"sample_offset_ns": 5.0, "external_phase_guard_ns": None,
             "capture_edge": "fall", "forwarded_clock_edge": "rise",
             "capture_clock": sample_clock, "ports": sorted(base.RETURNS), "verified": True,
             "offset_reference": "Nominal programmed MMCM falling-edge phase relative to the internal 100 MHz base clock; not an external-pin sampling position",
             "nominal_programmed_range_ns": [3.0, 7.0], "phase_step_ns": 1 / 56,
             "phase_step_range": [-112, 112], "phase_change_requires_disarmed": True,
             "external_phase_measured": False, "forward_phase_sweep": False,
             "limitations": ["MMCM phase accuracy, jitter, pin delay and external clock/data skew are not measured by this build.",
                             "Fine-step resolution is not phase accuracy; no external sampling-window guard is established.",
                             "Related-clock internal setup/hold is audited across the nominal programmed range; board qualification requires bench measurements."]},
            {"cells": cells, "mmcm": settings, "reports": reports,
             "phase_analysis": "Native related clocks with directional additional setup/hold uncertainty; no favorable phase credit",
             "native_and_zero_phase_paths_identical": True,
             "phase_control_test_required": True})


def arguments(directory):
    return {"extra_reports": EXTRA_REPORTS,
            "datasheet_parser": lambda text: datasheet(directory, text),
            "sampler_auditor": sampler, "clock_verifier": clock_verifier}
