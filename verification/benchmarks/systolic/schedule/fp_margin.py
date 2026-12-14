# SPDX-License-Identifier: Apache-2.0
"""Measure the guard layout's FP boundary timing before a uniform clock shift."""

import argparse
import csv
from pathlib import Path

from core import LAYOUT, read
from signoff import run_openroad

CROSSINGS = """
set fp {}
set rest {}
set members {}
foreach pin [get_fanout -flat -from [get_pins $gate/Y] -endpoints_only] {
    set name [get_full_name $pin]
    if {[string match */CLK $name]} {
        set cell [lindex [split $name /] 0]
        lappend fp $cell
        dict set members $cell 1
    }
}
if {[llength $fp] != 1678} {error "Unexpected guard FP clock connections"}
foreach cell [all_registers] {
    set name [get_full_name $cell]
    if {![dict exists $members $name]} {lappend rest $name}
}
set others [concat [get_cells $rest] [all_inputs] [all_outputs]]
set fp [get_cells $fp]
report_checks -from $fp -to $others -path_delay min_max -format json -group_path_count 1 > out.json
report_checks -from $others -to $fp -path_delay min_max -format json -group_path_count 1 > in.json
"""


def paths(corner, out):
    name = corner["corner"]
    gate = corner["phases"]["fp"]["gate"].split("/")[0]
    # Load exactly the same Liberty files, database, SPEF and SDC as signoff.
    original = (LAYOUT / "signoff/sta" / name / "sta.tcl").read_text()
    setup, _, _ = original.partition("report_parasitic_annotation")
    assert "set_propagated_clock" in setup and ">" not in setup
    d = out / name
    run_openroad(d, "cross", setup + f"\nset gate {gate}\n" + CROSSINGS, threads=1)
    for direction in ("in", "out"):
        checks = read(d / (direction + ".json"))["checks"]
        assert {r["path_type"] for r in checks} == {"min", "max"}
        for r in checks:
            yield {
                "corner": name,
                "direction": direction,
                "sense": r["path_type"],
                "slack_ns": round(r["slack"] * 1e9, 6),
                "source": r["startpoint"],
                "sink": r["endpoint"],
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out.resolve()
    gates = read(LAYOUT / "phase-gates/phase-gates.json")
    if not __debug__ or not gates["passed"] or len(gates["corners"]) != 9:
        parser.error("Require assertions and nine passed extracted corners")
    out.mkdir(parents=True)
    rows = [row for c in gates["corners"] for row in paths(c, out)]
    with (out / "fp_margin.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for d in ("in", "out"):
        for s in ("min", "max"):
            group = [r for r in rows if (r["direction"], r["sense"]) == (d, s)]
            print(min(group, key=lambda r: r["slack_ns"]))
