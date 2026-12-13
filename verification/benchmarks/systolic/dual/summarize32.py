# SPDX-License-Identifier: Apache-2.0
"""Collect nonlinear rail and 85 °C current screens for the three routed designs."""

import argparse
import csv
from pathlib import Path

from compare import read


def screen(power, case, variant, geometry):
    """Use KCL across physical M1 cuts, then check upper layers and vias."""
    folder = power / case / variant
    checks = read(power / (geometry + "-geometry.json"))
    fractions = {}
    for name in ("VDD", "VSS"):
        layer = read(folder / f"{name}-rows.json")
        fractions[name, "M1"] = layer["cut"]["fraction85"]
        fractions[name, "tap_proxy"] = layer["cell"]["one_finger_fraction85"]
        groups = read(folder / f"{name}-em.json")["groups"]
        for label, report in groups.items():
            if label == "M1":
                continue
            ratio = report["top"][0]["fraction85"]
            winner = checks["checks"][f"{case}/{variant}/{name}"]["upper"]
            fractions[name, label] = max(ratio, winner[label]["fraction85"])
    rail, feature = max(fractions, key=fractions.get)
    return {
        "rail": rail,
        "feature": feature,
        "fraction85": round(fractions[rail, feature], 5),
        "max_m1": round(max(x for (_, k), x in fractions.items() if k == "M1"), 5),
        "max_upper": round(
            max(x for (_, k), x in fractions.items() if k not in ("M1", "tap_proxy")), 5
        ),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "out",
        type=Path,
        help="Directory with sources.csv and rails.csv from compare.py",
    )
    for name in ("streamed", "sync", "phased"):
        ap.add_argument("--" + name, type=Path, required=True)
    args = ap.parse_args()
    data, em = [], []
    sources = {r["mode"]: r for r in csv.DictReader((args.out / "sources.csv").open())}
    rails = list(csv.DictReader((args.out / "rails.csv").open()))
    for mode, source in sources.items():
        p = getattr(args, mode)
        for row in rails:
            if (
                row["mode"] == mode
                and row["supply"] == "short-high"
                and row["launch"] == "routed"
            ):
                variant = "coupled-short-high-routed-2-5ps"
                em.append(
                    dict(
                        mode=mode,
                        work=row["work"],
                        test="screen",
                        **screen(
                            p,
                            row["work"],
                            variant,
                            "screen",
                        ),
                    )
                )
        cases = {}
        for path in sorted(p.glob("calibration/runs/*/review.csv")):
            (a,) = csv.DictReader(path.open())
            if a["upstream"] != "short-bypass" or a["sram_write"] != "guard":
                continue
            test = {
                ("3.3332", "slow-min", "au2", "0"): "low",
                ("3.3332", "aligned", "au2", "4"): "dense",
                ("3.3868", "aligned", "cu", "0"): "high",
            }.get(tuple(a[k] for k in ("source_V", "launch", "metal", "idle_loads")))
            if not test:
                continue
            assert test not in cases, f"Two {test} runs in {p}"
            cases[test] = (path.parent, a)
        for test in ("low", "dense", "high"):
            folder, a = cases[test]
            case = a["capture"]
            assert case == ("q8-step" if test == "low" else "q8-step_b1-write-fp")
            assert int(a["data_edges"]) == (64 if test == "low" else 160)
            assert (
                a["def_sha256"] == source["def_sha256"]
                and a["pnl_sha256"] == source["netlist_sha256"]
            )
            assert (
                float(a["replay_error_mV"]) < 0.35
                and read(folder / "check.json")["ready_ok"]
            )
            periodic = read(folder / "repetition.json")
            assert periodic["period"] == (4 if test == "low" else 2)
            variant = f"em-{a['case']}-5ps"
            current = read(p / case / variant / "summary.json")
            assert current["raw_sha256"] == a["raw_sha256"] == periodic["raw_sha256"]
            geometry = "low" if test == "low" else "dense"
            em.append(
                dict(
                    mode=mode,
                    work=case,
                    test=test,
                    **screen(p, case, variant, geometry),
                )
            )
            keys = (
                "source_V",
                "cycle",
                "rise_min_V",
                "fall_min_V",
                "core_min_V_all",
                "core_max_V_all",
                "sram_min_V",
                "io_min_V_all",
                "io_max_V_all",
                "fixed_period_min_V",
                "fixed_period_max_V",
                "feed_min_mA",
                "feed_max_mA",
                "U12_6_max_V",
                "receiver_midpoint_clearance_ns",
                "receiver_overshoot_V",
                "receiver_undershoot_V",
                "replay_error_mV",
                "step_ps",
                "raw_sha256",
            )
            data.append(
                dict(
                    mode=mode,
                    test=test,
                    **{k: a[k] for k in keys},
                    mean_core_mA=round(sum(current["VDD_mA"]), 4),
                    periodic_feed_mA=round(periodic["mean_feed_mA"], 4),
                )
            )
    assert len(data) == 9 and len(em) == 21
    for name, rows in (("nonlinear", data), ("current", em)):
        with (args.out / f"{name}.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
