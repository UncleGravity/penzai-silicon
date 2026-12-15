#!/usr/bin/env python3
"""Audit Rev 3 phase clocks on the routed database and all nine extracted corners.

Check both sides of each falling-edge enable register. The AND must hold its
enable through the falling edge and see a stable value by the next rising
edge. Use the design's existing derates and uncertainty, with no exceptions.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from implement import routed_layout
from signoff import PVT_CORNERS, RC_CORNERS, corner_libs, run_openroad, timing_inputs

PHASES = {"mac", "meta", "fp"}

AUDIT = r"""
set clk [get_clocks link]
if {[get_property $clk period] != 40.0} {error "Expected 25 MHz link"}
set_propagated_clock $clk
set sta_report_default_digits 8
set grp [list "gated clock"]
set paths [find_timing_paths -path_group $grp -path_delay max -group_path_count 32]
if {[llength $paths] != $phase_count} {error "Expected $phase_count gated clocks, found [llength $paths]"}
set capture {}
set out [open coverage.txt w]
foreach path $paths {
    set q [get_property $path startpoint]
    set pin [get_property $path endpoint]
    set name [get_full_name [get_nets -of_objects $q]]
    set y [get_pins -of_objects [get_cells -of_objects $pin] -filter "direction == output"]
    set sinks {}
    foreach f [get_fanout -flat -from $y -endpoints_only] {
        set n [get_full_name $f]
        if {[string match */CLK $n]} {lappend sinks $n}
    }
    lappend capture [get_pins "[get_full_name [get_cells -of_objects $q]]/D"]
    puts $out "$name [get_full_name $q] [get_full_name $pin] [join $sinks]"
}
close $out
foreach {label option value} [list gates -path_group $grp enables -to $capture] {
    report_checks $option $value -path_delay min_max -group_path_count 32 -format json > $label.json
    report_checks $option $value -path_delay min_max -group_path_count 32 -format full_clock_expanded -no_line_splits > $label.rpt
}
set out [open sinks.txt w]
foreach pin [get_pins -hierarchical */CLK] {puts $out [get_full_name $pin]}
close $out
report_check_types -min_pulse_width -max_count 100000 -no_line_splits -digits 7 > pulses.rpt
report_parasitic_annotation -report_unannotated > annotation.rpt
"""


def pulse_widths(work: Path) -> dict:
    sinks = set((work / "sinks.txt").read_text().splitlines())
    widths = {}
    for line in (work / "pulses.rpt").read_text().splitlines():
        if not line.endswith(("(MET)", "(VIOLATED)")):
            continue
        pin, level, _, _, slack, status = line.split()
        key = pin, level.strip("()")
        if key in widths or not math.isfinite(float(slack)):
            raise ValueError(f"Invalid pulse check {line}")
        widths[key] = min(-1e-8, float(slack)) if status == "(VIOLATED)" else float(slack)
    if not sinks or set(widths) != {(p, edge) for p in sinks for edge in ("high", "low")}:
        raise ValueError(f"Incomplete or unexpected clock-pulse coverage in {work}")
    return widths


def review(work: Path, expected_phases=PHASES) -> dict:
    pulses = pulse_widths(work)
    phases, seen, endpoints = {}, set(), {}
    for line in (work / "coverage.txt").read_text().splitlines():
        net, q, gate, *sinks = line.split()
        phase = net.split(".")[-1].removeprefix("run_").replace("\\", "")
        if (phase not in expected_phases or phase in phases or not sinks
                or len(set(sinks)) != len(sinks) or seen.intersection(sinks)
                or any("scratchpad" in p for p in sinks)):
            raise ValueError(f"Unexpected gate or clock sinks on {net}")
        seen.update(sinks)
        data = q.removesuffix("/Q") + "/D"
        endpoints[gate] = endpoints[data] = phase
        phases[phase] = {
            "enable": q, "gate": gate, "sinks": len(sinks),
            "pulse_slack_ns": min(pulses[p, edge] for p in sinks for edge in ("high", "low")),
        }
    if phases.keys() != expected_phases or len(endpoints) != 2 * len(expected_phases):
        raise ValueError(f"Incomplete or duplicated gates in {work}")

    if "snapshot" in expected_phases:
        counts = {phase: row["sinks"] for phase, row in phases.items()}
        expected = {"mac": 920, "pair": 336, "meta": 384, "snapshot": 961, "fp": 1678}
        if "acc[0]" in expected_phases:
            expected["fp"] -= 1024
            expected.update({f"acc[{i}]": 128 for i in range(8)})
        if counts != expected:
            raise ValueError(f"Unexpected gated clock split in {work}: {counts}")

    # OpenRCX starts at the pad's core-facing output. The external port is
    # intentionally outside the die RC model and uses the SDC input ramp.
    missing = {pin.strip() for pin in (work / "annotation.rpt").read_text().splitlines()} - {"clk_PAD"}
    for label, kind in (("gates", "gated_clk"), ("enables", "check")):
        rows = json.loads((work / f"{label}.json").read_text())["checks"]
        if len(rows) != 2 * len(expected_phases):
            raise ValueError(f"Expected one setup and one hold path per clock in {work}/{label}.json")
        for row in rows:
            target, sense = row["endpoint"], row["path_type"]
            item = phases[endpoints[target]]
            key = label + {"min": "_hold_ns", "max": "_setup_ns"}[sense]
            gate = label == "gates"
            launch, capture = ("fall", "fall" if sense == "min" else "rise") if gate else ("rise", "fall")
            expected = item["gate"] if gate else item["enable"].removesuffix("/Q") + "/D"
            if (target != expected or row["type"] != kind or key in item
                    or row["source_clock"] != "link" or row["target_clock"] != "link"
                    or row["source_clock_edge"] != launch or row["target_clock_edge"] != capture
                    or not math.isfinite(row["slack"])):
                raise ValueError(f"Unexpected {key} clock path at {target}")
            if gate and (row["startpoint"] != item["enable"]
                         or not row["source_path"][0]["cell"].endswith("__dfxtn_2")
                         or not re.search(r"__and2_[24]$", row["source_path"][-1]["cell"])):
                raise ValueError(f"Expected falling-edge register driving AND at {target}")
            for path in ("source_clock_path", "source_path", "target_clock_path"):
                if not row[path] or any(p["pin"] in missing for p in row[path]):
                    raise ValueError(f"Missing or unannotated {path} at {target}")
            item[key] = row["slack"] * 1e9
    return {"corner": work.name, "phases": phases, "pulse_checks": len(pulses),
            "pulse_slack_ns": min(pulses.values())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--layout", type=Path, help="Defaults to the selected candidate or BUILD/eco-final")
    parser.add_argument("--out", type=Path, help="Defaults to LAYOUT/phase-gates")
    parser.add_argument("--pair", action="store_true", help="Require the additional run_pair gate in the two-array experiment")
    parser.add_argument("--snapshot", action="store_true", help="Require the paired pipeline with a dedicated handoff clock")
    parser.add_argument("--banked", action="store_true", help="Require snapshot and eight accumulator gates")
    args = parser.parse_args()
    if args.banked:
        args.snapshot = True
    expected_phases = PHASES | {"pair"} if args.pair or args.snapshot else PHASES
    if args.snapshot:
        expected_phases |= {"snapshot"}
    if args.banked:
        expected_phases |= {f"acc[{i}]" for i in range(8)}
    layout = (args.layout or routed_layout(args.build)).resolve()
    out = (args.out or layout / "phase-gates").resolve()
    (out / "phase-gates.json").unlink(missing_ok=True)
    cfg = json.loads((args.build / "resolved-config.json").read_text())
    inputs = timing_inputs(layout / "chip_top.odb", layout / "chip_top.sdc", layout / "signoff/spef", cfg)

    def corner(job):
        rc, pvt = job
        work = out / f"{rc}_{pvt}"
        lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)]
        lines += [f"read_db {{{layout}/chip_top.odb}}",
                  f"read_spef {{{layout}/signoff/spef/{rc}.spef}}",
                  f"read_sdc {{{layout}/chip_top.sdc}}", f"set phase_count {len(expected_phases)}", AUDIT]
        run_openroad(work, "gate", "\n".join(lines), threads=1)
        return review(work, expected_phases)

    jobs = [(rc, pvt) for rc in RC_CORNERS for pvt, _ in PVT_CORNERS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        corners = list(pool.map(corner, jobs))
    worst = {k: min(p[k] for c in corners for p in c["phases"].values()) for k in
             ("gates_setup_ns", "gates_hold_ns", "enables_setup_ns", "enables_hold_ns")}
    worst["pulse_slack_ns"] = min(c["pulse_slack_ns"] for c in corners)
    passed = min(worst.values()) >= 0
    result = {"passed": passed, "worst": worst, "corners": corners, "inputs": inputs}
    (out / "phase-gates.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(worst, indent=2))
    if not passed:
        raise SystemExit("Phase clock checks failed")


if __name__ == "__main__":
    main()
