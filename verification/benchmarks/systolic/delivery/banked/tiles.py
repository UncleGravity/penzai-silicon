# SPDX-License-Identifier: Apache-2.0
"""Reduce full-tile energy, supplementary voltage checks and current-density screens."""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

from summarize32 import screen
from windows import CASES, SCREENS

WRITE = "q8-step_b1-write-fp"


def report(path, rows):
    rows = list(rows)
    with path.open("w") as f:
        out = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def energy(guard, banked):
    for case in ("q2_tile256", "q4_tile256"):
        a, b = [
            json.loads((d / "captures" / case / "energy.json").read_text()) for d in (guard, banked)
        ]
        assert a["netlist_sha256"] != b["netlist_sha256"]
        assert a["census"]["operations"] == b["census"]["operations"]
        assert a["total_ns"] == b["total_ns"] == 40 * b["census"]["cycles"]
        for scenario, data in a["sram"].items():
            other = b["sram"][scenario]
            assert abs(data["energy_nJ"] - other["energy_nJ"]) < 1e-6
            old, new = data["total_nominal_nJ"], other["total_nominal_nJ"]
            yield {
                "case": case,
                "sram": scenario,
                "cycles": b["census"]["cycles"],
                "time_us": b["total_ns"] / 1000,
                "guard_uJ": round(old / 1000, 6),
                "banked_uJ": round(new / 1000, 6),
                "change_pct": round(100 * (new / old - 1), 3),
            }


def windows(power):
    for case in CASES:
        for model in ("fixed", "fit"):
            for trial in ("control", "fill4"):
                base = power / "windows" / case / model / trial
                rows = []
                for endpoint in SCREENS:
                    r = json.loads((base / endpoint / "checked.json").read_text())
                    assert (r["endpoint"], r["case"], r["model"], r["trial"]) == (
                        endpoint,
                        case,
                        model,
                        trial,
                    )
                    rows.append(r)
                extrema = {
                    k: (max if "max" in k else min)(r[k] for r in rows)
                    for k in (
                        "min_V",
                        "max_V",
                        "min_sram_V",
                        "feed_max_V",
                        "rise_min_V",
                        "fall_min_V",
                        "io_min_V",
                        "io_max_V",
                    )
                }
                yield dict(case=case, model=model, fill=trial, cases=len(rows), **extrema)


def currents(power):
    for case in (*CASES, "q8-step", WRITE):
        key = "coupled-short-high-routed-2-5ps"
        yield dict(case=case, burst=key, **screen(power, case, key, "screen"))
    for trial in ("control", "fill4"):
        for bias in ("low-hot", "high-base", "high-base-i0"):
            key = f"em-banked-{trial}-{bias}-5ps"
            yield dict(case=WRITE, burst=key, **screen(power, WRITE, key, "live"))


def writes(power):
    # Use the existing live checks, including the independently integrated
    # voltages, raw waveform hash, receiver crossings and source feedback.
    from readback import raw_read
    from write_grid import FEEDS

    base = Path(__file__).resolve().parents[2] / "paired/power"
    for trial in ("control", "fill4"):
        for bias in ("low-hot", "high-base", "high-base-i0"):
            run = power / "calibration/runs" / f"banked-{trial}-{bias}"
            text = subprocess.check_output([sys.executable, base / "summarize.py", run], text=True)
            (row,) = csv.DictReader(text.splitlines())
            info = json.loads((run / "params.json").read_text())
            assert row["launch"] == "aligned" and row["capture"] == WRITE
            assert info["index"] == (0 if bias.endswith("i0") else 2)
            stats = power / WRITE / f"em-{run.name}-5ps" / "summary.json"
            current = json.loads(stats.read_text())
            assert current["raw_sha256"] == row["raw_sha256"]
            _, signals = raw_read(run)
            feeds = [signals[a] - signals[b] for a, b in zip(FEEDS[:3], FEEDS[3:])]
            yield dict(
                fill=trial,
                bias=bias,
                index=info["index"],
                **{
                    k: row[k]
                    for k in (
                        "source_V",
                        "core_min_V",
                        "core_max_V",
                        "sram_min_V",
                        "rise_min_V",
                        "fall_min_V",
                        "io_min_V_all",
                        "io_max_V_all",
                        "receiver_midpoint_clearance_ns",
                        "replay_error_mV",
                    )
                },
                feed_max_V=round(max(v.max() for v in feeds), 7),
                mean_core_mA=round(sum(current["VDD_mA"]), 4),
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("guard", type=Path)
    p.add_argument("normal", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error("Enable assertions for comparison")
    args.out.mkdir(exist_ok=True)
    report(args.out / "energy.csv", energy(args.guard, args.normal))
    report(args.out / "windows.csv", windows(args.normal))
    report(args.out / "currents.csv", currents(args.normal))
    report(args.out / "write-spice.csv", writes(args.normal))
