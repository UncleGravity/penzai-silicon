# SPDX-License-Identifier: Apache-2.0
"""Compare two matching Guard power outputs, including the assumed current margin."""

import argparse
import csv
import json
import math
from itertools import product
from pathlib import Path


def windows(root, case):
    f = Path(root) / "captures" / case
    a = json.loads((f / "activity.json").read_text())
    r = json.loads((f / "transient-ir-report.json").read_text())
    assert a["status"] == "PASS" and not a["forced_gate_pins"]
    assert a["vcd_sha256"] == r["vcd_sha256"] and a["netlist_sha256"] == r["netlist_sha256"]
    assert a["sram_commands"] == r["sram_commands"] and r["core_current_scale"] == 1.1
    return a, r


def compare(guard, banked):
    for case in ("q8-step_b1-write-fp", "q8-readback"):
        a, b = windows(guard, case)
        c, d = windows(banked, case)
        first = a["high_activity"]["first_cycle_zero_based"]
        assert c["high_activity"]["first_cycle_zero_based"] == first
        assert a["duration_ps"] == c["duration_ps"] and a["sram_commands"] == c["sram_commands"]
        for win in ("busy", "high-activity"):
            row = {
                "case": case,
                "window": win,
                "first_cycle": 0 if win == "busy" else first,
                "cycles": a["duration_ps"] // 40_000 if win == "busy" else 5,
            }
            for key, r in (("guard", b), ("banked", d)):
                reg = r["registers"][win]
                members = [gate for gate, n in reg["registers"].items() if n in (1678, 654, 128)]
                assert len(members) == (1 if key == "guard" else 9)
                assert sum(reg["registers"][gate] for gate in members) == 1678
                logic = r["logic_edges"]["busy_mw" if win == "busy" else "peak_mw"]
                clock = r["logic_edges"]["clocks"][win + "_mw"]
                ff = reg["internal_mw"]
                scaler = sum(reg["domain_mw"][gate] for gate in members)
                total = r["modeled_core_mW"][win]
                assert math.isclose(total, 1.1 * (logic + clock + ff))
                for name, value in (
                    ("logic", logic),
                    ("clock", clock),
                    ("ff", ff),
                    ("scaler_ff_subset", scaler),
                    ("cells_1p10x", total),
                ):
                    row[f"{key}_{name}_mW"] = round(value, 6)
            row["delta_pct"] = round(
                100 * (d["modeled_core_mW"][win] / b["modeled_core_mW"][win] - 1), 4
            )
            yield row


def screen(root, design, *, extra_peak=None):
    normal = root / "normal"
    windows = [
        ("matched", normal / "scan", "rw"),
        ("peak", (extra_peak or normal) / "scan-peak", "w"),
    ]
    if design == "Banked":
        for mode, suite in (
            ("compute", "scan"),
            ("compute", "scan-overlap"),
            ("read", "scan"),
            ("write", "scan"),
        ):
            name = (
                ("compute-peak" if suite == "scan" else "compute-overlap")
                if mode == "compute"
                else mode
            )
            windows.append((name, root / mode / suite, "r" if mode == "read" else "w"))
    for name in ("abut", "abut-slow", "abut-fast"):
        if (normal / f"scan-{name}").exists():
            windows.append((name, normal / f"scan-{name}", "rw"))
    for suite, path, ops in windows:
        serial = suite.startswith("compute-") or suite in ("read", "write")
        seen = {}
        for kind, model, op in product(("control", "fill4"), ("fixed", "fit"), ops):
            measurements = {}
            for f in sorted((path / model / kind).glob(f"{op}*/checked.json")):
                data = json.loads(f.read_text())
                assert data["residual"] < 1e-7 and data["max_iteration_error_V"][-1] < 1e-5
                assert data["mode"] == (
                    "compute" if suite.startswith("compute-") else suite if serial else "normal"
                )
                assert (
                    data["trial"] == kind
                    and data["model"] == model
                    and data["endpoint"] == f.parent.name
                )
                measurements[f.parent.name] = data
            assert measurements and seen.setdefault(op, set(measurements)) == set(measurements), (
                path
            )
            if suite == "matched":
                assert len(measurements) == 32
            label = suite if serial or suite == "peak" else ("readback" if op == "r" else "write")
            summary = {
                "design": design,
                "MHz": 12.5 if serial else 25,
                "work": label,
                "fill": "mixed" if kind == "control" else "small",
                "model": model,
                "cases": len(measurements),
            }
            summary["low_case"] = min(measurements, key=lambda ep: measurements[ep]["min_V"])
            summary["high_case"] = max(measurements, key=lambda ep: measurements[ep]["max_V"])
            for k in (
                "min_V",
                "max_V",
                "min_sram_V",
                "rise_min_V",
                "fall_min_V",
                "io_min_V",
                "io_max_V",
                "feed_max_V",
            ):
                summary[k] = round(
                    (max if "max_" in k else min)(r[k] for r in measurements.values()), 6
                )
            yield dict(**summary, suite="selected" if serial else suite)


def live(guard, banked):
    for design, root in (("Guard", guard), ("Banked", banked)):
        for trial in ("control", "fill4"):
            folder = root / "normal"
            if design == "Guard":
                r = json.loads((folder / f"live/{trial}-lower/rlo/result.json").read_text())
                io = r["io_V"]
                rx = r["receiver_V"]
            else:
                r = json.loads(
                    (
                        folder
                        / f"live-{trial}/return-q8-readback-ff-data-10-split-low-index0/review.json"
                    ).read_text()
                )
                assert not r["rx_crossing_errors"] and r["io_screen"]
                io = [r["io_floor_V"], r["io_peak_V"]]
                rx = [r["rx_min_V"], r["rx_max_V"]]
            assert r["passes_current_check"]
            row = {"design": design, "fill": "mixed" if trial == "control" else "small"}
            for part in ("core", "sram"):
                for key in ("min_V", "max_V", "t_min_ns"):
                    row[part + "_" + key] = round(r[part][key], 6)
            for part, values in (("feed", r["feed_V"]), ("io", io), ("rx", rx)):
                row[part + "_min_V"], row[part + "_max_V"] = [round(x, 6) for x in values]
            yield row


def save(path, rows):
    if rows:
        with path.open("w") as f:
            writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("guard", type=Path)
    p.add_argument("banked", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--guard-peak", type=Path)
    p.add_argument(
        "--live", action="store_true", help="Include the four low-side return simulations"
    )
    a = p.parse_args()
    assert __debug__
    a.out.mkdir(exist_ok=True, parents=True)
    if a.live:
        save(a.out / "read-spice.csv", list(live(a.guard, a.banked)))
    save(a.out / "cell-power.csv", list(compare(a.guard / "normal", a.banked / "normal")))
    rows = list(screen(a.guard, "Guard", extra_peak=a.guard_peak)) + list(
        screen(a.banked, "Banked")
    )
    save(a.out / "rail-screen.csv", [r for r in rows if not r["suite"].startswith("abut")])
    save(a.out / "filler-stress.csv", [r for r in rows if r["suite"].startswith("abut")])
