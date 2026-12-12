"""Compare every pinned digital pad mode, then replay the selected loads at each PVT."""

import argparse
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import transitions as tr
from analyse import SOLVERS
from bundle import ROOT


def drive_modes(text):
    """Bound the Liberty interpolant by checking all characterized vertices."""
    if 'time_unit : "1ns";' not in text or any(
        float(re.search(rf"slew_{side}_threshold_pct_{edge} : ([\d.]+);", text)[1])
        != expected
        for edge in ("rise", "fall")
        for side, expected in (("lower", 10), ("upper", 90))
    ):
        raise ValueError("Expected 10–90% Liberty transitions in ns")
    modes = {}
    for cell in text.split('cell ("')[1:]:
        name = cell.split('"', 1)[0]
        if 'pin ("PAD") {' not in cell:
            continue
        pad = cell.split('pin ("PAD") {')[1].split('pin ("', 1)[0]
        if not re.search(r'direction : "(inout|output)";', pad):
            continue
        intrinsic = float(re.search(r"\bcapacitance : ([\d.]+);", pad)[1])
        limit = float(re.search(r"max_transition : ([\d.]+);", pad)[1])
        modes[name] = {}
        for arc in pad.split("timing () {")[1:]:
            if 'related_pin : "A";' not in arc:
                continue
            condition = re.search(r'when : "([^"]+)"', arc)[1]
            if condition in modes[name]:
                raise ValueError(f"Duplicate output mode {name} {condition}")
            row = {"limit_ns": limit}
            for edge in ("rise", "fall"):
                table = arc.split(f"{edge}_transition (")[1].split("}")[0]
                ramps, caps, values = [
                    np.array(re.findall(r"-?\d+\.\d+", line), float)
                    for line in table.split(";")[:3]
                ]
                values = values.reshape(len(ramps), len(caps))
                if (
                    caps[0] != intrinsic
                    or not np.all(np.diff(caps) > 0)
                    or not np.all(np.diff(ramps) > 0)
                    or not np.all(values > 0)
                ):
                    raise ValueError(f"Unexpected table for {name} {condition}")
                row[f"unloaded_{edge}_min_ns"] = float(values[:, 0].min())
                row[f"table_{edge}_min_ns"] = float(values.min())
            modes[name][condition] = row
    counts = {k.removeprefix("gf180mcu_ocd_io__"): len(v) for k, v in modes.items()}
    if counts != {"bi_24t": 2, "bi_a": 8, "bi_t": 8}:
        raise ValueError(f"Review changed output cells or modes first: {counts}")
    return modes


def compare_legacy(io):
    """Check the 24t Liberty block against the FD version in the same PDK."""

    def pad(path):
        text = path.read_text().replace("gf180mcu_fd_io", "gf180mcu_ocd_io")
        return text.split(f'cell ("{tr.CELL}") {{')[1].split('cell ("')[0].strip()

    return {
        f.name: pad(f)
        == pad(io.parent / "gf180mcu_fd_io/lib" / f.name.replace("_ocd_", "_fd_"))
        for f in sorted((io / "lib").glob("gf180mcu_ocd_io__*.lib"))
    }


def inputs(build, layout, pad, pdk):
    report = layout / "pad-load/pad-load.json"
    data = json.loads(report.read_text())
    tr.check(layout / "chip_top.odb", data["odb_sha256"])
    tr.check(ROOT / data["loads"], data["load_sha256"])
    gds = build / "backend-final/final/gds/chip_top.gds"
    flat = json.loads((pad / "flat-results.json").read_text())
    if not flat["netgen"] or flat["cell"] != tr.CELL or data["cell"] != tr.CELL:
        raise ValueError("Require the selected 24t pad and a matching LVS result")
    tr.check(gds, flat["gds_sha256"])
    tr.check(pad / "norm-pex.spice", flat["pex_sha256"])
    tr.check(pdk / "libs.tech/ngspice/sm141064.ngspice", flat["corner_model_sha256"])
    simulator = tr.sha(Path(shutil.which("ngspice")))
    if SOLVERS.get(simulator) != "stock-47":
        raise ValueError("Use the pinned stock ngspice build for this comparison")
    io = pdk / "libs.ref/gf180mcu_ocd_io"
    tr.check(io / "spice/gf180mcu_ocd_io.spice", flat["reference_sha256"])
    pins = {f"c2h_data[{i}]" for i in range(8)} | {"irq", "c2h_valid", "h2c_ready"}
    cases, libs = [], {}
    for pvt in tr.CORNERS:
        lib = io / "lib" / f"gf180mcu_ocd_io__{pvt}.lib"
        libs[pvt] = tr.sha(lib)
        rows = [c for c in data["corners"] if c["liberty"] == lib.name]
        if {c["corner"].split("_")[0] for c in rows} != {"min", "nom", "max"} or len(
            rows
        ) != 3:
            raise ValueError(f"Need all three RC corners at {pvt}")
        for c in rows:
            tr.check(lib, c["liberty_sha256"])
            if set(c["cases"]["board"]) != pins:
                raise ValueError(f"Incomplete return pin coverage at {pvt}")
        for pin in sorted(pins):
            points = [c["cases"]["board"][pin] for c in rows]
            if any(
                x["tied_controls"] != {"IE": "0", "SL": "0", "OE": "1"} for x in points
            ):
                raise ValueError(f"Unexpected drive mode for {pin}")
            (load,) = {x["external_pf"] for x in points}
            axis = rows[0]["a_to_pad_slew_axis_ns"]
            lo, hi = axis[0], axis[-1]
            low = min(x["min_a_slew_ns"] for x in points)
            high = max(x["a_slew_ns"] for x in points)
            if not 0 < low <= high <= hi:
                raise ValueError(f"Unexpected A-pin range on {pin}")
            cases.extend([(pvt, pin, "min", low, load), (pvt, pin, "max", high, load)])
            if low < lo:
                cases.append((pvt, pin, "table-edge", lo, load))
    lib = io / "lib/gf180mcu_ocd_io__ss_125C_2v97.lib"
    modes = drive_modes(lib.read_text())
    return (
        lib,
        cases,
        {
            "gds_sha256": flat["gds_sha256"],
            "pex_sha256": flat["pex_sha256"],
            "odb_sha256": data["odb_sha256"],
            "pad_load_sha256": tr.sha(report),
            "liberty_sha256": libs,
            "model_sha256": flat["corner_model_sha256"],
            "simulator_sha256": simulator,
            "strict_pad_sweep_pass": data["all_pass"],
            "24t_same_as_fd_after_rename": compare_legacy(io),
            "output_modes": modes,
            "all_modes_fail_rise": all(
                row["table_rise_min_ns"] > row["limit_ns"]
                for m in modes.values()
                for row in m.values()
            ),
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--layout", type=Path, required=True)
    p.add_argument("--pad", type=Path, required=True, help="Final pad_pex.py output")
    p.add_argument("--pdk", type=Path, default=tr.DEFAULT_PD)
    a = p.parse_args()
    lib, cases, report = inputs(a.build, a.layout, a.pad, a.pdk)
    a.out.mkdir(parents=True)
    (a.out / "bi_24t.spice").symlink_to((a.pad / "norm-pex.spice").resolve())

    def run(case):
        pvt, pin, which, slew, cap = case
        cfg = tr.CORNERS[pvt][:3]
        result = tr.run(
            a.out / pvt / pin / which, a.pdk, a.out, (*cfg, cap), 0, slew, 5
        )
        return {
            "pvt": pvt,
            "pin": pin,
            "sample": which,
            "a_ns": slew,
            "external_pf": cap,
            "pex_ns": result,
        }

    with ThreadPoolExecutor(max_workers=3) as pool:
        report["cases"] = list(pool.map(run, cases))
    report["ranges_ns"] = {}
    for pvt in tr.CORNERS:
        actual = [
            x["pex_ns"]
            for x in report["cases"]
            if x["pvt"] == pvt and x["sample"] != "table-edge"
        ]
        report["ranges_ns"][pvt] = {
            e: [min(v), max(v)]
            for e in ("rise", "fall")
            if (v := [x[e + "_transition"] for x in actual])
        }
    report["scope"] = (
        "Diagnostic. Fast A-to-PAD, OE high, ideal rails at each Liberty PVT, "
        "lumped external loads. Alternative modes at SS only. Strict pad check unchanged."
    )
    (a.out / "summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    print(lib.name, report["ranges_ns"], "strict pass", report["strict_pad_sweep_pass"])


if __name__ == "__main__":
    main()
