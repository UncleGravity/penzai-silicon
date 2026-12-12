"""Compare Rev 3 return-pad slews at zero and at retained external loads."""

import argparse
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from host_link_review import RETURNS
from implement import routed_layout
from signoff import (
    DEFAULT_BUILD,
    PVT_CORNERS,
    RC_CORNERS,
    ROOT,
    corner_libs,
    run_openroad,
)

LOADS = Path(__file__).resolve().parent / "constraints/pad-loads.json"
LOADS_SHA256 = "af9a5330e77989ef854569a2dff091c666dcded133a9f52fbd77b6b49e83a2c7"
CELL = "gf180mcu_ocd_io__bi_24t"


def external_loads(path=LOADS):
    """Use only the reviewed corners[].output_loads.external_pf from the channel study."""
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != LOADS_SHA256:
        raise ValueError(f"Unreviewed external pad loads in {path}")
    return json.loads(raw)["external_pf"]


def axis(table, i):
    values = table.split(f'index_{i}("', 1)[1].split('"', 1)[0]
    return list(map(float, values.split(",")))


def fast_tables(pad):
    """Read only combinational A → PAD with IE=SL=0 and OE=1."""
    arcs = [arc for arc in pad.split("timing () {")[1:]
            if 'related_pin : "A";' in arc and 'when : "!IE&OE&!SL";' in arc]
    if len(arcs) != 1:
        raise ValueError("Expected one fast A-to-PAD arc")
    tables = {}
    for edge in ("rise", "fall"):
        body = arcs[0].split(f"{edge}_transition (", 1)[1].split("}", 1)[0]
        x, y = axis(body, 1), axis(body, 2)
        rows = [list(map(float, r.split(","))) for r in re.findall(r'"([^"]+)"', body.split("values(", 1)[1])]
        if (len(x) < 2 or len(x) != len(rows) or len(y) < 2 or any(len(row) != len(y) for row in rows)
                or x != sorted(set(x)) or y != sorted(set(y))
                or not all(math.isfinite(v) and v > 0 for row in [x, y, *rows] for v in row)):
            raise ValueError(f"Malformed {edge} transition table")
        tables[edge] = (x, y, rows)
    if tables["rise"][:2] != tables["fall"][:2]:
        raise ValueError("Unexpected fast arc axes")
    return tables


def envelope(table, total_pf):
    """At this total load, bound every interpolated slew in the input ramp table."""
    _, caps, rows = table
    for i, (left, right) in enumerate(zip(caps, caps[1:])):
        if left <= total_pf <= right:
            t = (total_pf - left) / (right - left)
            values = [row[i] + t * (row[i + 1] - row[i]) for row in rows]
            return [min(values), max(values)]
    raise ValueError(f"Load {total_pf} pF outside fast A-to-PAD table")


def audit(layout, work, cfg, pvt, rc, loads):
    name = f"{rc}_{pvt}"
    libs = corner_libs(cfg, pvt)
    lib = next(Path(path) for path in libs if "gf180mcu_ocd_io__" in path)
    cell = lib.read_text().split(f'cell ("{CELL}")', 1)[1].split('cell ("', 1)[0]
    pad = cell.split('pin ("PAD")', 1)[1].split('pin ("', 1)[0]
    limit = float(re.search(r"max_transition\s*:\s*([\d.]+)", pad)[1])
    max_pf = float(re.search(r"max_capacitance\s*:\s*([\d.]+)", pad)[1])
    # Read the fast A-to-PAD output table separately from the PAD-to-Y receiver.
    tables = fast_tables(pad)
    a_axis, load_axis, _ = tables["rise"]
    pin_pf = float(re.search(r"\bcapacitance\s*:\s*([\d.]+)", pad)[1])
    if load_axis[0] != pin_pf:
        raise ValueError(f"First table load must match the standalone PAD capacitance in {lib.name}")
    receive = cell.split('when : "!CS&IE&!OE";', 1)[1].split('cell_rise (', 1)[1]
    setup = [f"read_liberty {{{path}}}" for path in libs] + [
        f"read_db {{{layout}/chip_top.odb}}",
        f"read_spef {{{layout}/signoff/spef/{rc}.spef}}",
        f"read_sdc {{{layout}/chip_top.sdc}}",
        "set_propagated_clock [all_clocks]",
        "set_cmd_units -time ns -capacitance pF",
        "set sta_report_default_digits 7",
    ]
    logs = []
    lines = setup.copy()
    for scenario in ("zero", "board", "board_data_only"):
        # Separate the explicit data-only case from each layout's real OE wiring.
        if scenario == "board_data_only":
            logs.append(run_openroad(work, name, "\n".join(lines), threads=1))
            lines = setup.copy()
        for signal, port, pin in RETURNS:
            load = 0.0 if scenario == "zero" else loads[signal]
            lines.append(f"set_load -pin_load {load} [get_ports {{{port}}}]")
            if scenario == "board_data_only" and signal.startswith("c2h_data"):
                # During a transfer OE is steady. Retain the enable arcs in both other cases.
                inst = pin.rsplit("/", 1)[0]
                lines.append(f"set_case_analysis 1 [get_pins {{{inst}/OE}}]")
        lines.append(f"puts {{SCENARIO {scenario}}}")
        for signal, port, pin in RETURNS:
            inst = pin.rsplit("/", 1)[0]
            lines.extend([
                f"puts {{SIGNAL {signal}}}",
                f"puts [get_property [get_cells {{{inst}}}] ref_name]",
                f"report_slews [get_pins {{{pin}}}]",
                f"report_slews [get_pins {{{inst}/PAD}}]",
                f"report_net [get_full_name [get_nets -of_objects [get_pins {{{inst}/PAD}}]]]",
            ])
            if scenario in ("board", "board_data_only"):
                for control in ("SL", "IE", "OE"):
                    lines.append(f"report_constant [get_pins {{{inst}/{control}}}]")
        lines.append("report_check_types -max_slew -max_capacitance -violators -no_line_splits -digits 7")
    logs.append(run_openroad(work, name + "_data", "\n".join(lines), threads=1))
    cases = {}
    for section in "\n".join(logs).split("SCENARIO ")[1:]:
        scenario, *blocks = section.split("SIGNAL ")
        scenario = scenario.strip()
        cases[scenario] = {}
        for block in blocks:
            signal, master, body = block.split("\n", 2)
            if master != CELL:
                raise ValueError(f"{signal} uses {master}, expected {CELL}")
            a_pin = re.search(r"/A\s+\^ ([\d.]+):([\d.]+) v ([\d.]+):([\d.]+)", body)
            driver = re.search(r"/PAD driver\s+\^ ([\d.]+):([\d.]+) v ([\d.]+):([\d.]+)", body)
            if not a_pin or not driver:
                raise ValueError(f"Missing slews for {name}/{scenario}/{signal}")
            a = list(map(float, a_pin.groups()))
            rise_min, rise, fall_min, fall = map(float, driver.groups())
            if scenario == "board_data_only" and min(rise_min, fall_min) <= 0:
                raise ValueError(f"Unexpected zero data slew for {name}/{signal}")
            if scenario == "board_data_only":
                controls = dict(re.findall(r"^(SL|IE|OE) ([01])\b", body, re.MULTILINE))
                if controls != {"SL": "0", "IE": "0", "OE": "1"}:
                    raise ValueError(f"Expected fast output mode for {name}/{signal}, got {controls}")
            total = float(re.search(r"Total capacitance:\s+([\d.]+)", body)[1])
            cases[scenario][signal] = {
                "external_pf": 0.0 if scenario == "zero" else loads[signal],
                "total_pf": total, "a_slew_ns": max(a), "min_a_slew_ns": min(a),
                "a_outside_table": min(a) < min(a_axis) or max(a) > max(a_axis),
                "rise_ns": rise, "fall_ns": fall,
                "over_transition": max(rise, fall) > limit, "over_capacitance": total > max_pf,
            }
            if scenario == "board":
                cases[scenario][signal]["tied_controls"] = dict(
                    re.findall(r"^(SL|IE|OE) ([01])\b", body, re.MULTILINE)
                )
            if scenario == "board_data_only":
                cases[scenario][signal]["fast_table_ns"] = {
                    edge: envelope(table, total) for edge, table in tables.items()
                }
        if cases[scenario].keys() != loads.keys():
            raise ValueError(f"Incomplete return set for {name}/{scenario}")
    if len(cases) != 3:
        raise ValueError(f"Incomplete load sweep for {name}")
    return {"corner": name, "liberty": lib.name, "max_transition_ns": limit,
            "liberty_sha256": sha256(lib.read_bytes()).hexdigest(),
            "a_to_pad_slew_axis_ns": a_axis, "a_to_pad_load_axis_pf": load_axis,
            "fast_unloaded_ns": {edge: envelope(table, load_axis[0]) for edge, table in tables.items()},
            "pad_to_y_slew_axis_ns": axis(receive, 1), "pad_to_y_load_axis_pf": axis(receive, 2),
            "max_capacitance_pf": max_pf, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--layout", type=Path, help="Default to BUILD/candidate if present, else BUILD/eco-final")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--require-clean", action="store_true",
                        help="Require both the routed signoff report and the loaded pad sweep to pass")
    args = parser.parse_args()
    build = args.build.resolve()
    layout = (args.layout or routed_layout(build)).resolve()
    work = args.out.resolve() if args.out else layout / "pad-load"
    cfg = json.loads((build / "resolved-config.json").read_text())
    loads = external_loads()
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(audit, layout, work, cfg, pvt, rc, loads[pvt])
                   for pvt, _ in PVT_CORNERS for rc in RC_CORNERS]
        rows = [job.result() for job in futures]
    passed = all(not (p["over_transition"] or p["over_capacitance"])
                 for row in rows for case in row["cases"].values() for p in case.values())
    report = {
        "all_pass": passed,
        "scope": "OpenSTA PAD driver transition screen. FF/TT/SS paired with low/nominal/high lumped external loads. "
                 "Board case reports actual pad controls. Data-only case explicitly holds the eight "
                 "return byte output enables high for comparison. No Liberty waiver applied.",
        "fast_table_scope": "Diagnostic only. Min/max over all characterized input ramps for A-to-PAD with "
                            "SL=IE=0 and OE=1. No OE transitions or extrapolation. OpenSTA 26Q4 can include "
                            "disabled slow-mode slews in its maximum. The strict check keeps its raw results.",
        "cell": CELL, "loads": str(LOADS.relative_to(ROOT)), "load_sha256": LOADS_SHA256,
        "odb_sha256": sha256((layout / "chip_top.odb").read_bytes()).hexdigest(), "corners": rows,
    }
    (work / "pad-load.json").write_text(json.dumps(report, indent=2) + "\n")
    for row in rows:
        print(row["corner"], {key: sum(p["over_transition"] for p in case.values())
                              for key, case in row["cases"].items()})
    if args.require_clean:
        signoff = json.loads((layout / "signoff/signoff-report.json").read_text())
        if not signoff["all_signoff_pass"] or not passed:
            raise SystemExit("Electrical signoff open. See signoff-report.json and pad-load.json.")


if __name__ == "__main__":
    main()
