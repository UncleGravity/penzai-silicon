# SPDX-License-Identifier: Apache-2.0
"""Summarize verified speech endpoint replays across the matched clip set."""

import argparse
import csv
import sys
from pathlib import Path
from statistics import fmean


def compare(records, count):
    panels = {}
    for r in records:
        key = r["workload"]
        if key.startswith("bonsai"):
            continue
        panel = panels.setdefault(r["design"], {})
        if key in panel:
            raise ValueError(f"Duplicate replay {key} in {r['design']}")
        panel[key] = r
    ref = next(iter(panels.values()), {})
    if (
        len(panels) < 2
        or len(ref) != count
        or any(p.keys() != ref.keys() for p in panels.values())
    ):
        raise ValueError(f"Expected {count} matching speech replays in every design")
    clips = {k.partition("-")[2] for k in ref}
    arms = ("conv_int4", "ffn_int4")
    assert len(clips) * 2 == count and all(
        arm + ("-" + c if c else "") in ref for arm in arms for c in clips
    )
    for design, panel in panels.items():
        for k in ref:
            for field in ("outputs", "h2c_words", "c2h_bytes", "host", "host_y"):
                if panel[k][field] != ref[k][field]:
                    raise ValueError((design, k, field))
        for arm in (*arms, "both"):
            keys = [k for k in ref if arm == "both" or k.startswith(arm)]
            yield aggregate(design, arm, panel, ref, keys)


def aggregate(design, arm, panel, ref, keys):
    def total(field, p=panel):
        return sum(int(p[k][field]) for k in keys)

    def delta(field):
        return round(100 * (total(field) / total(field, ref) - 1), 4)

    def saved(field):
        return [100 * (1 - float(panel[k][field]) / float(ref[k][field])) for k in keys]

    gains = saved("cycles")
    result = {
        "design": design,
        "model": arm,
        "samples": len(keys),
        "exact_outputs": total("outputs"),
        "mean_seconds": round(total("cycles") / 25e6 / len(keys), 6),
        "time_saved_mean_pct": round(fmean(gains), 4),
        "time_saved_min_pct": round(min(gains), 4),
        "time_saved_max_pct": round(max(gains), 4),
        "acc_reads": total("acc_reads"),
        "acc_writes": total("acc_writes"),
        "acc_grants": total("acc_grants"),
        "bank3_increase_pct": delta("acc_grants"),
        "all_grants_saved_pct": -delta("all_grants") or 0.0,
        "engine_grants_saved_pct": -delta("engine") or 0.0,
    }
    for k in panel[keys[0]]:
        if k.startswith("sram_mj_"):
            result[k.replace("sram_mj_", "mean_sram_saved_pct_")] = round(
                fmean(saved(k)), 4
            )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("results", type=Path)
    p.add_argument("--count", type=int, default=18)
    a = p.parse_args()
    if not __debug__:
        p.error("Keep assertions enabled")
    with a.results.open() as stream:
        items = list(compare(csv.DictReader(stream), a.count))
    out = csv.DictWriter(sys.stdout, fieldnames=items[0], lineterminator="\n")
    out.writeheader()
    out.writerows(items)
