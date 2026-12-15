# SPDX-License-Identifier: Apache-2.0
"""Collect verified voltage envelopes. Refuse incomplete or mismatched sweeps."""

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path

from core import digest, read
from rails import READ, SUITES, WRITE, suite

ENDPOINTS = ("wlo", "whi", "rlo", "rhi")
LIVE = {
    "fill4": ENDPOINTS,
    "groups": ("wlo", "whi", "rlo"),
    "groups-fill": ("rlo",),
    "groups-mapped": ("rlo",),
    "both-lower": ("rlo",),
}


def reference(path, rows):
    # Original clock and 350 ps advance must both reproduce the schedule study.
    for name, job, table in (("w", WRITE, "fp_writes.csv"), ("r", READ, "fp_readback.csv")):
        with (path / table).open() as f:
            old = list(csv.DictReader(f))
        for ep in (name + "lo", name + "hi"):
            for trial, shift in (("control", "0"), ("advance", "-350")):
                r = rows["static", trial][ep]
                (ref,) = [
                    v
                    for v in old
                    if v["case"] == job
                    and v["shift_ps"] == shift
                    and float(v["core_V"]) == r["source_V"]
                ]
                for k in ("min_V", "max_V", "rise_min_V", "fall_min_V", "min_sram_V", "worst_ns"):
                    assert abs(float(ref[k]) - r[k]) <= 5.01e-7, (ep, k, ref[k], r[k])


def reduced(root):
    rows = defaultdict(dict)
    for mode in SUITES:
        group = mode.removeprefix("mapped-")
        nominal = 3.43 if group.startswith("lower") else 3.446
        for ep in ENDPOINTS:
            expected = set(suite(mode, ep))
            with (root / mode / (ep + ".csv")).open() as f:
                for row in csv.DictReader(f):
                    trial, tag = row.pop("trial"), row.pop("endpoint")
                    expected.remove((trial, tag))
                    r = {k: float(x) for k, x in row.items()}
                    assert all(math.isfinite(x) for x in r.values())
                    assert abs(r["source_V"] - nominal * (0.995 if ep.endswith("lo") else 1.005)) < 1e-8
                    assert (
                        min(r["rise_min_V"], r["fall_min_V"])
                        == r["min_V"]
                        <= r["min_sram_V"]
                        <= r["max_V"]
                    )
                    rows[group, trial][tag] = r
            assert not expected, (mode, ep, expected)
    # Verify that matching conditions agree across two independent sweeps.
    for trial in ("control", "fill4", "groups", "groups-fill"):
        for ep, corner in zip(ENDPOINTS, ("Cu-2", "Cu-2", "Au-0", "Cu-0"), strict=True):
            r = rows["corners", trial][f"{ep}-{corner}-hot"]
            assert r == rows["fitted", trial][ep], (trial, ep)
    for mode in ("slow-fill", "fast-fill"):
        for trial in ("control", "fill4"):
            assert rows[mode, trial]["wlo"]["min_V"] != rows["fitted", trial]["wlo"]["min_V"]
    reference(Path(__file__).resolve().parent.parent / "schedule", rows)
    for (suite_name, name), batch in rows.items():

        def lo(k, records=batch):
            return min(row[k] for row in records.values())

        def hi(k, records=batch):
            return max(row[k] for row in records.values())

        entry = {"suite": suite_name, "trial": name, "count": len(batch)}
        for prefix, job in (("w", "write"), ("r", "read")):
            voltage, tag = min((row["min_V"], ep) for ep, row in batch.items() if ep.startswith(prefix))
            entry[job + "_min_V"] = voltage
            entry[job + "_at"] = tag
        entry.update(
            rise_min_V=lo("rise_min_V"),
            fall_min_V=lo("fall_min_V"),
            sram_min_V=lo("min_sram_V"),
            core_max_V=hi("max_V"),
            peak_at=max(batch, key=lambda ep: batch[ep]["max_V"]),
            feed_max_V=hi("feed_max_V"),
            io_min_V=lo("io_min_V"),
            io_max_V=hi("io_max_V"),
        )
        yield entry


def drops(root):
    for table in ("static", "fitted"):
        for trial in ("control", "board50", "groups-mapped"):
            mode = "mapped-" + table if trial == "groups-mapped" else table
            for ep in ("wlo", "rlo"):
                r = read(root / mode / trial / ep / "rail.json")
                keys = ("source_to_fingers_mV", "wires_mV", "grid_mV")
                assert abs(sum(r[k] for k in keys) - 1000 * (r["source_V"] - r["min_V"])) < 1e-6
                assert abs(r["local_vdd_V"] - r["local_vss_V"] - r["min_V"]) < 1e-7
                yield {
                    "model": table,
                    "trial": trial,
                    "endpoint": ep,
                    **{
                        k: r[k]
                        for k in ("worst_ns", "source_V", *keys, "local_vdd_V", "local_vss_V", "min_V")
                    },
                }


def live(root):
    for name, endpoints in LIVE.items():
        for ep in endpoints:
            d = root / "live" / name / ep
            r = read(d / "result.json")
            assert r["endpoint"] == ep and r["trial"] == name and r["passes_current_check"]
            assert digest(d / "signals.raw") == r["raw_sha256"]
            dc = 3.41285 if name == "both-lower" else (3.42877 if ep.endswith("lo") else 3.46323)
            assert f"Vsource buckavg 0 {dc}\n" in (d / "deck.cir").read_text()
            if ep.startswith("w"):
                assert r["replay_error_mV"] < 0.35
            else:
                assert len(r["receiver_V"]) == 2
            yield {
                "trial": name,
                "endpoint": ep,
                "source_V": dc,
                "core_min_V": r["core"]["min_V"],
                "core_max_V": r["core"]["max_V"],
                "worst_ns": r["core"]["t_min_ns"],
                "sram_min_V": r["sram"]["min_V"],
                "feed_max_V": r["feed_V"][1],
                "io_min_V": r["io_V"][0],
                "io_max_V": r["io_V"][1],
                "rx_min_V": r.get("receiver_V", [""])[0],
                "replay_error_mV": r.get("replay_error_mV", ""),
            }


def save(path, records):
    rows = list(records)
    with path.open("w") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 7) if isinstance(v, float) else v for k, v in row.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    args = ap.parse_args()
    save(args.root / "comparison.csv", reduced(args.root))
    save(args.root / "drops.csv", drops(args.root))
    save(args.root / "spice.csv", live(args.root))
