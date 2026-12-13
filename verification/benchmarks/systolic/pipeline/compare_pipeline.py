# SPDX-License-Identifier: Apache-2.0
"""Verify like-for-like Penzai endpoint trials and report 25 MHz transport time."""

import argparse
import csv
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "paired/replay"))
from summarize import rows, traffic

PRIMARY = ["conv_int4", "ffn_int4", "bonsai1", "bonsai8", "bonsai16"]


def compare(path, control, cached):
    values = rows(path)
    for r, base in zip(values, control, strict=True):
        if not re.fullmatch("[0-9a-f]{64}", r["sha256"]):
            raise ValueError(f"Missing data fingerprint in {path}")
        for key in (
            "name",
            "m",
            "n",
            "k",
            "tk",
            "bits",
            "sha256",
            "tiles",
            "written",
            "read",
        ):
            if r[key] != base[key]:
                raise ValueError((path, r["name"], key, r[key], base[key]))
        traffic(r, paired=True, streamed=not cached)
        t = r["stats"]
        assert len(t) == 64
        for a, b in ((32, 36), (37, 42), (43, 45), (47, 49)):
            if t[a:b] != base["stats"][a:b]:
                raise ValueError(
                    (path, r["name"], "traffic", t[a:b], base["stats"][a:b])
                )
        assert t[52] <= t[6]
        assert t[54] == r["m"] * r["n"] * (r["k"] // 32)
        assert 0 <= t[53] - t[55] <= t[7]
        assert t[63] <= t[57] <= t[56] <= min(t[6], t[55])
        assert t[63] <= t[54] <= t[53]
        assert sum(t[32:42]) == t[58] + sum(t[59:61])
        assert sum(t[59:61]) <= t[58] <= r["cycles"]
    t = [sum(col) for col in zip(*(r["stats"] for r in values), strict=True)]
    cycles = sum(r["cycles"] for r in values)
    if sum(t[:32]) - cycles != (0 if path.stem in ("bonsai8", "bonsai16") else 20):
        raise ValueError("Run each speech trial separately, group Bonsai 1/8/16")
    ref = sum(r["cycles"] for r in control)
    return {
        "design": path.parent.name,
        "workload": path.stem,
        "outputs": sum(r["m"] * r["n"] for r in values),
        "cycles": cycles,
        "seconds": cycles / 25e6,
        "saved_pct": round(100 * (1 - cycles / ref), 4),
        "mac_cycles": t[6],
        "scale_tail": t[7],
        "mac_fire": t[52],
        "scale_busy": t[53],
        "scale_fire": t[54],
        "scale_overlap": t[55],
        "scale_during_mac": t[56],
        "mac_fire_while_scaling": t[57],
        "both_fire": t[63],
        "grant_clocks": t[58],
        "wx": t[59],
        "wmeta": t[60],
        "bank3_grants": t[36],
        "writes": t[51],
        "grants": sum(t[32:42]),
        "wire_bytes": 4 * t[43] + t[44],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "designs", type=Path, nargs="+", help="Control directory first, then variants"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--only", nargs="+", help="Select specific replay labels")
    group.add_argument(
        "--all", action="store_true", help="All nine speech clips plus text"
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("Keep assertions enabled")
    with (HERE.parent / "paired/results.csv").open() as stream:
        reference = {(r["design"], r["workload"]): r for r in csv.DictReader(stream)}
    labels = sorted(name for mode, name in reference if mode == "streamed")
    names = labels if args.all else args.only or PRIMARY
    table = []
    for name in names:
        if name not in labels:
            parser.error(f"Unrecognized workload {name}")
        filename = name + ".jsonl"
        control = rows(args.designs[0] / filename)
        for folder in args.designs:
            cached = folder.name in ("cache", "cache2", "fast", "fast2", "guard")
            summary = compare(folder / filename, control, cached)
            ref = reference["cached" if cached else "streamed", name]
            assert summary["outputs"] == int(ref["outputs"])
            assert summary["grants"] == int(ref["all_grants"])
            assert summary["writes"] == int(ref["writes"])
            assert summary["bank3_grants"] == int(ref["acc_grants"])
            assert summary["wire_bytes"] == int(ref["h2c_words"]) * 4 + int(
                ref["c2h_bytes"]
            )
            table.append(summary)
    writer = csv.DictWriter(sys.stdout, fieldnames=table[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(table)


if __name__ == "__main__":
    main()
