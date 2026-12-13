# SPDX-License-Identifier: Apache-2.0
"""Review a powered pipeline route and compare against the 32-lane sync reference."""

import argparse
import csv
import sys
from pathlib import Path

DUAL = Path(__file__).resolve().parents[1] / "dual"
sys.path.insert(0, str(DUAL))
from compare import audit, read
from summarize32 import screen


def split_endpoints(power, rails, hashes):
    """Match both source endpoints against the exact same netlist, capture and profile."""
    for row in rails:
        if row["supply"] == "stress":
            continue
        low = row["supply"] == "short-low"
        core, io = (3.4228, 3.2835) if low else (3.4572, 3.3165)
        prefix = f"split-{core:.6f}-{io:.6f}-coupled-{row['supply']}-{row['launch']}-"
        indices = [2] if row["launch"] == "aligned" else range(4)
        results = []
        for i in indices:
            r = read(power / row["work"] / f"{prefix}{i}-5ps" / "rail.json")
            assert (r["layout"], r["netlist"]) == hashes[row["mode"]]
            assert r["index"] == i and r["step_ps"] == 5
            assert abs(core - r["dc_V"]) < 1e-8 and abs(io - r["io_dc_V"]) < 1e-8
            assert r["case"] == row["work"] and r["skew"] == row["launch"]
            assert r["high_activity"]["first_cycle_zero_based"] == row["first"]
            assert r["residual"] < 1e-7 and r["max_iteration_error_V"][-1] < 1e-5
            results.append(r)
        record = dict(row, core_V=core, io_V=io)
        record["min_index"] = min(results, key=lambda r: r["min_V"])["index"]
        for k in (
            "rise_min_V",
            "fall_min_V",
            "min_V",
            "min_sram_V",
            "max_V",
            "io_min_V",
            "io_max_V",
        ):
            record[k] = round((max if "max" in k else min)(r[k] for r in results), 6)
        yield record


def summarize(power, out, *, single=False, guard=False):
    if not __debug__:
        raise ValueError("Enable assertions")
    energy, rails, hashes, nonlinear, current = [], [], {}, [], []
    mode = "guard" if guard else "fast" if single else "fast2"
    audit(mode, power, energy, rails, hashes)
    layout, netlist = hashes[mode]
    with (DUAL / "energy.csv").open() as f:
        ref = {r["work"]: r for r in csv.DictReader(f) if r["mode"] == "sync"}
    for item in energy:
        case = item["work"]
        # Eight paired panels, seven intermediate B3 exchanges per panel.
        assert int(ref[case]["sram_ops"]) - item["sram_ops"] == 8 * 7 * 16 * 2
        assert item["ns"] < int(ref[case]["ns"])
    for work in sorted({row["work"] for row in rails}):
        result = screen(power, work, "coupled-short-high-routed-2-5ps", "screen")
        current.append(dict(work=work, test="screen", **result))
    detailed = (
        ("split-low", "split-high", "split-max", "split-min", "cycle-min", "cycle-max")
        if single
        else (
            "low",
            "dense",
            "high",
            "overlap",
            "pair",
            "split-pair",
            "split-high",
            "split-q2",
        )
    )
    if guard:
        detailed = ("cycle-min", "cycle-max", "trim-min", "trim-max")
    for name in detailed:
        folder = power / "calibration/runs" / name
        with (folder / "review.csv").open() as f:
            (row,) = csv.DictReader(f)
        assert (row["def_sha256"], row["pnl_sha256"]) == (layout, netlist)
        assert row["case"] == name and row["sram_write"] == "guard"
        assert (
            read(folder / "check.json")["ready_ok"]
            and float(row["replay_error_mV"]) < 0.35
        )
        work = row["capture"]
        geometry = "dense" if name == "high" else name
        variant = f"em-{name}-5ps"
        stats = read(power / work / variant / "summary.json")
        assert stats["raw_sha256"] == row["raw_sha256"]
        if name in ("low", "dense", "high"):
            period = read(folder / "repetition.json")
            assert period["raw_sha256"] == row["raw_sha256"]
            assert period["period"] == (4 if name == "low" else 2)
        current.append(
            dict(work=work, test=name, **screen(power, work, variant, geometry))
        )
        params = read(folder / "params.json")
        if single or guard:
            # Independent fixture, rail and SRAM choices on the same five clocks.
            core, io, wire, index = {
                "split-low": (3.4228, 3.2835, "au2", 2),
                "split-high": (3.4572, 3.3165, "cu", 2),
                "split-max": (3.4572, 3.3165, "cu", 0),
                "trim-min": (3.42877, 3.3165, "cu", 2),
                "trim-max": (3.46323, 3.3165, "cu", 2),
                "cycle-max": (3.4572, 3.2835, "cu", 0),
                "cycle-min": (3.4228, 3.3165, "cu", 2),
                "split-min": (3.4228, 3.3165, "cu", 2),
            }[name]
            assert work == "q8-step_b1-write-fp" and int(row["cycle"]) == 534
            assert (float(row["source_V"]), params["io_V"]) == (core, io)
            assert (row["metal"], params["index"]) == (wire, index)
        replay = read(folder / "check.json")
        extra = {}
        if single or guard:
            assert replay["step_ps"] in (1.25, 0.625)
            coarse = read(folder / "coarse-check.json") if replay["step_ps"] < 1.25 else replay
            assert coarse["step_ps"] == 1.25 and coarse["ready_ok"] and coarse["residual"] < 1e-7
            extra.update(replay_ps=replay["step_ps"], original_error_mV=round(coarse["error_mV"], 6))
        nonlinear.append(
            dict(
                **row,
                **extra,
                io_source_V=params.get("io_V", row["source_V"]),
                sram_index=params["index"],
                mean_core_mA=round(sum(stats["VDD_mA"]), 4),
            )
        )
    out.mkdir(parents=True, exist_ok=True)
    for name, items in (
        ("energy", energy),
        ("rails", rails),
        ("split", list(split_endpoints(power, rails, hashes))),
        ("nonlinear", nonlinear),
        ("current", current),
    ):
        prefix = "guard-" if guard else "single-" if single else ""
        with (out / f"{prefix}{name}.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=items[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(items)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("power", type=Path)
    p.add_argument("out", type=Path)
    route = p.add_mutually_exclusive_group()
    route.add_argument("--guard", action="store_true", help="Check the snapshot-gated route")
    route.add_argument(
        "--single", action="store_true", help="Check the single-read fast route"
    )
    args = p.parse_args()
    summarize(args.power, args.out, single=args.single, guard=args.guard)
