#!/usr/bin/env python3
"""Explain reported fanout excess on routed Rev 3 nets without relaxing the SDC.

Only actual antenna diode pins are subtracted from the logic count. OpenSTA
keeps every physical load for timing, slew and capacitance, including diodes.
This report never clears project fanout flags or changes signoff status.
"""

import argparse
import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from implement import routed_layout
from signoff import PVT_CORNERS, RC_CORNERS, corner_libs, run_openroad

LIB = "gf180mcu_as_sc_mcu7t3v3"
LIMIT = 9
AUDIT = r"""
if {[get_property [get_clocks link] period] != 40.0} {error "Expected 25 MHz"}
set_propagated_clock [get_clocks link]
report_parasitic_annotation -report_unannotated > annotation.rpt
report_check_types -max_fanout -violators -no_line_splits > raw.rpt
set fp [open loads.txt w]
foreach name $drivers {
    set out [get_pins $name]
    set net [get_nets -of_objects $out]
    set clocks {}
    set data {}
    puts $fp "NET $name [get_full_name $net]"
    foreach p [get_pins -of_objects $net] {
        set inst [get_cells -of_objects $p]
        puts $fp "PIN [get_full_name $p] [get_property $p direction] [get_property $inst ref_name]"
        if {[string match */CLK [get_full_name $p]]} {
            lappend clocks $p
            lappend data [get_pins "[get_full_name $inst]/D"]
        }
    }
    report_check_types -max_slew -max_capacitance -net $net -max_count 1000 \
        -digits 8 -no_line_splits > [string map {/ .} $name].rpt
    report_net -digits 8 [get_full_name $net] > [string map {/ .} $name].net
    # Clock branches are launch/capture paths, not combinational data arcs.
    set filters [list -through $out]
    if {[llength $clocks]} {set filters [list -from $clocks -to $data]}
    foreach {opt pins} $filters {
        foreach sense {min max} {
            set paths [find_timing_paths $opt $pins -path_delay $sense]
            if {![llength $paths]} {error "No $sense timing path $opt $name"}
            foreach path $paths {
                puts $fp "PATH $opt $sense [get_property $path slack]"
            }
        }
    }
}
close $fp
"""


def flags(text):
    rows = {}
    section = None
    for line in text.splitlines():
        if line.startswith("max "):
            section = line
        if section == "max fanout" and line.strip():
            if line.startswith(("Pin ", "-", "max ")):
                continue
            # OpenSTA can omit the slack column for a one-load violation.
            pin, limit, count, *rest = line.split()
            if (pin in rows or not re.fullmatch(r"\w+/[QY]", pin) or int(limit) != LIMIT
                    or int(count) <= LIMIT or rest[-1] != "(VIOLATED)"):
                raise ValueError(f"Unexpected fanout row {line}")
            rows[pin] = int(count)
    return rows


def classify(driver, total, pins):
    if ([p for p, (direction, _) in pins.items() if direction == "output"] != [driver]
            or len(pins) != total + 1):
        raise ValueError(f"Wrong driver or load count at {driver}")
    diodes, loads = [], []
    for pin, (direction, cell) in pins.items():
        if not cell.startswith(LIB + "__") or (pin != driver and direction != "input"):
            raise ValueError(f"Unexpected terminal {pin} {cell}")
        if pin == driver:
            continue
        if pin.endswith("/DIODE") != (cell == LIB + "__diode_2"):
            raise ValueError(f"Unexpected diode terminal {pin} {cell}")
        (diodes if pin.endswith("/DIODE") else loads).append(pin)
    clock = any(p.endswith("/CLK") for p in loads)
    if not loads or (clock and not all(p.endswith("/CLK") for p in loads)):
        raise ValueError(f"Unexpected functional loads at {driver}")
    return dict(total=total, clock=clock, antenna_diodes=sorted(diodes), non_diode_loads=sorted(loads))


def mux_table_limit(lib):
    """The SS and FF mux4_2 models omit max_capacitance. Never invent one."""
    mux = lib.split(f"cell ({LIB}__mux4_2) {{")[1].split("\n  cell (")[0].split("pin (Y) {")[1]
    if "max_capacitance" in mux:
        return None
    if not re.search(r"lu_table_template \(delay_template_7x7\) \{\s*variable_1 : total_output_net_capacitance;", lib):
        raise ValueError("Unknown mux load axis")
    axes = re.findall(r'(?:cell_rise|cell_fall|rise_transition|fall_transition) \(delay_template_7x7\)'
                      r'\s*\{\s*index_1 \([^"]*"([^"]+)"', mux)
    if len(axes) != 4 * mux.count("timing () {") or not axes:
        raise ValueError("Incomplete mux delay/slew tables")
    return min(float(axis.split(",")[-1]) for axis in axes)


def electrical(text, driver, pins, net, mux_limit):
    checks = {"max slew": {}, "max capacitance": {}}
    section = None
    for line in text.splitlines():
        if line in checks:
            section = line
        elif line.strip() and not line.startswith(("Pin ", "-")):
            pin, limit, value, slack, status = line.split()
            values = list(map(float, (limit, value, slack)))
            if (not section or pin in checks[section] or not all(map(math.isfinite, values))
                    or values[2] < 0 or status != "(MET)"):
                raise ValueError(f"Failed or duplicate electrical check {line}")
            checks[section][pin] = dict(limit=values[0], actual=values[1], margin=values[2], pin=pin)
    result = {}
    if not checks["max capacitance"] and pins[driver][1] == LIB + "__mux4_2" and mux_limit:
        total = re.search(r"Total capacitance:\s*([.\d-]+)", net)[1]
        value = max(map(float, total.split("-")))
        if not 0 < value <= mux_limit:
            raise ValueError(f"Outside characterized load range at {driver}")
        result["table_load_pf"] = dict(actual=value, table_max=mux_limit)
    elif checks["max capacitance"].keys() == {driver}:
        result["cap_pf"] = checks["max capacitance"][driver]
    else:
        raise ValueError(f"Missing capacitance check on {driver}")
    if checks["max slew"].keys() != pins.keys():
        raise ValueError(f"Missing electrical checks on {driver}")
    return dict(slew_ns=min(checks["max slew"].values(), key=lambda r: r["margin"]), **result)


def read_corner(work, raw, mux_limit):
    if flags((work / "raw.rpt").read_text()) != raw:
        raise ValueError(f"Fanout differs from saved signoff in {work}")
    annotations = (work / "annotation.rpt").read_text()
    if ("Found 0 partially unannotated drivers." not in annotations
            or set(raw).intersection(annotations.split())):
        raise ValueError(f"Incomplete extraction in {work}")
    topology, metrics = {}, {}
    for block in (work / "loads.txt").read_text().split("NET ")[1:]:
        first, *lines = block.splitlines()
        driver, net = first.split()
        pins, paths = {}, {}
        for line in lines:
            kind, key, a, b = line.split()
            if kind == "PIN" and key not in pins:
                pins[key] = (a, b)
            elif kind == "PATH" and math.isfinite(float(b)):
                paths[key, a] = min(paths.get((key, a), math.inf), float(b))
            else:
                raise ValueError(f"Unexpected terminal or path {line}")
        row = classify(driver, raw[driver], pins)
        opts = ("-from", "-to") if row["clock"] else ("-through",)
        if driver in topology or paths.keys() != {(o, s) for o in opts for s in ("min", "max")}:
            raise ValueError(f"Missing or duplicated timing coverage for {driver}")
        topology[driver] = dict(net=net, **row)
        prefix = driver.replace("/", ".")
        report = (work / f"{prefix}.rpt").read_text()
        net_report = (work / f"{prefix}.net").read_text()
        metrics[driver] = dict(setup_ns=min(paths[o, "max"] for o in opts),
                               hold_ns=min(paths[o, "min"] for o in opts),
                               **electrical(report, driver, pins, net_report, mux_limit))
    if topology.keys() != raw.keys():
        raise ValueError(f"Missing fanout nets in {work}")
    return topology, metrics


def summarize(rows, corners):
    def margin(value):
        return value["margin"] if isinstance(value, dict) else value

    worst = {}
    for key in ("setup_ns", "hold_ns", "slew_ns", "cap_pf") if rows else ():
        value, driver, corner_name = min((margin(m[key]), d, n) for n, c in corners.items()
                                         for d, m in c.items() if key in m)
        worst[key] = dict(margin=value, driver=driver, corner=corner_name, check=corners[corner_name][driver][key])
    maximum = max((len(r["non_diode_loads"]) for r in rows.values()), default=0)
    return dict(
        project_fanout_pass=not rows, project_limit=LIMIT, flagged=len(rows),
        above_nine_without_diodes=[d for d, r in rows.items() if len(r["non_diode_loads"]) > LIMIT],
        clock_nets=sum(r["clock"] for r in rows.values()),
        max_physical=max((r["total"] for r in rows.values()), default=0),
        max_non_diode=maximum, diode_loads=sum(len(r["antenna_diodes"]) for r in rows.values()),
        liberty_max_fanout=None, worst=worst,
        missing_liberty_cap_checks=[(n, d, m["table_load_pf"]) for n, c in corners.items()
                                    for d, m in c.items() if "table_load_pf" in m],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--layout", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    layout = (args.layout or routed_layout(args.build)).resolve()
    out = (args.out or layout / "fanout").resolve()
    limits = re.findall(r"^set_max_fanout (.*)$", (layout / "chip_top.sdc").read_text(), re.MULTILINE)
    if len(limits) != 1 or not re.fullmatch(rf"{LIMIT}(?:\.0+)? \[current_design\]", limits[0]):
        raise ValueError(f"Expected a project-wide fanout limit of {LIMIT}")
    cfg = json.loads((args.build / "resolved-config.json").read_text())
    raw, mux_limits = None, {}
    for pvt, _ in PVT_CORNERS:
        lib, = cfg["CELL_LIBS"][f"*_{pvt}"]
        text = Path(lib).read_text()
        mux_limits[pvt] = mux_table_limit(text)
        if (not text.startswith(f"library ({LIB}__{pvt})") or "default_fanout_load : 1;" not in text
                or re.search(r"\b(?:default_max_fanout|max_fanout|fanout_load)\s*:", text)):
            raise ValueError(f"Recheck fanout units and limits in {lib}")
        for rc in RC_CORNERS:
            report = layout / f"signoff/sta/{rc}_{pvt}/checks.rpt"
            found = flags(report.read_text())
            if raw is not None and found != raw:
                raise ValueError(f"Expected identical fanout flags in {report}")
            raw = found

    def corner(job):
        rc, pvt = job
        work = out / f"{rc}_{pvt}"
        lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)]
        lines += [f"read_db {{{layout}/chip_top.odb}}",
                  f"read_spef {{{layout}/signoff/spef/{rc}.spef}}",
                  f"read_sdc {{{layout}/chip_top.sdc}}",
                  f"set drivers {{{' '.join(sorted(raw))}}}", AUDIT]
        run_openroad(work, "fanout", "\n".join(lines), threads=1)
        return work.name, *read_corner(work, raw, mux_limits[pvt])

    rows, corners = {}, {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name, topology, metrics in pool.map(corner, [(r, p) for r in RC_CORNERS for p, _ in PVT_CORNERS]):
            if rows and rows != topology:
                raise ValueError(f"Different routed loads in {name}")
            rows = topology
            corners[name] = metrics
    summary = summarize(rows, corners)
    result = dict(summary=summary, drivers=rows, corners=corners,
                  odb_sha256=hashlib.sha256((layout / "chip_top.odb").read_bytes()).hexdigest())
    (out / "fanout.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if summary["above_nine_without_diodes"] or any(w["margin"] < 0 for w in summary["worst"].values()):
        raise SystemExit("Functional fanout or timing limit exceeded")


if __name__ == "__main__":
    main()
