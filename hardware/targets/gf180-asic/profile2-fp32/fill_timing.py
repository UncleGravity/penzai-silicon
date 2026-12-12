#!/usr/bin/env python3
"""Compare routed STA with the actual GF180 dummy metal treated as grounded.

This is a sensitivity experiment. It does not model floating islands or
modify the production layout, rules, or signoff reports.
"""
import argparse
import re
import json
from pathlib import Path

import klayout.db as db

from implement import DEFAULT_BUILD, digest, read_json, routed_layout
from signoff import PVT_CORNERS, RC_CORNERS, extract_rc, run_sta_corner


def overlay(gds: Path, original: Path, dest: Path) -> dict:
    layout = db.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    text = original.read_text()
    if (top.name != "chip_top" or layout.dbu != .001 or
            "UNITS DISTANCE MICRONS 2000" not in text):
        raise ValueError("Unexpected top cell or GDS/DEF unit scale")
    headers = list(re.finditer(r"(?m)^ +- VSS \( PIN VSS \).*$", text))
    if len(headers) != 1:
        raise ValueError("Expected exactly one VSS special net")
    split = headers[0].end()
    counts = {}
    with dest.open("x") as out:
        out.write(text[:split])
        for metal, layer in enumerate((34, 36, 42, 46, 81), 1):
            index = layout.find_layer(layer, 4)
            if index is None:
                raise ValueError(f"Missing fill on metal {metal}")
            shapes = db.Region(top.begin_shapes_rec(index))
            if shapes.is_empty() or not shapes.non_rectangles().is_empty():
                raise ValueError(f"Expected rectangular fill on metal {metal}")
            counts[metal] = shapes.count()
            for poly in shapes.each():
                b = poly.bbox()
                out.write(f"\n      + RECT Metal{metal} ( {2*b.left} {2*b.bottom} )"
                          f" ( {2*b.right} {2*b.top} )")
        out.write(text[split:])
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--out", type=Path, required=True, help="New scratch directory")
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    layout, final = routed_layout(build), build / "backend-final/final"
    cfg = read_json(build / "resolved-config.json")
    gds = final / "gds/chip_top.gds"
    for ext in ("odb", "def", "sdc"):
        name = "chip_top." + ext
        if digest(layout / name) != digest(final / ext / name):
            raise ValueError(f"Backend and selected {name} differ")
    out.mkdir(parents=True, exist_ok=False)
    original, proxy = layout / "chip_top.def", out / "grounded.def"
    counts = overlay(gds, original, proxy)
    report = {"scope": "Grounded-fill timing sensitivity only", "fill": counts,
              "gds_sha256": digest(gds), "def_sha256": digest(original),
              "proxy_sha256": digest(proxy), "corners": []}
    saved = read_json(layout / "signoff/signoff-report.json")
    baseline = {c["corner"]: c for c in saved["corners"]}
    ok = True
    for rc in RC_CORNERS:
        spef = extract_rc(proxy, cfg, out / "spef", rc, threads=1)
        control = layout / f"signoff/spef/{rc}.spef"
        if spef.read_bytes().split(b"*D_NET", 1)[1] == control.read_bytes().split(b"*D_NET", 1)[1]:
            raise ValueError(f"Fill had no effect in {rc} extraction")
        for pvt, _ in PVT_CORNERS:
            row = run_sta_corner(layout / "chip_top.odb", layout / "chip_top.sdc",
                                 spef, cfg, out, pvt, rc)
            for kind in ("setup", "hold"):
                key = kind + "_slack_ns"
                row["baseline_" + key] = baseline[row["corner"]][key]
                ok &= row[key] >= 0
            report["corners"].append(row)
            print(row["corner"], row["setup_slack_ns"], row["hold_slack_ns"], flush=True)
    report["timing_pass"] = ok
    (out / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    if not ok:
        raise SystemExit("Grounded-fill sensitivity failed timing")


if __name__ == "__main__":
    main()
