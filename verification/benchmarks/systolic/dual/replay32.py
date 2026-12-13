# SPDX-License-Identifier: Apache-2.0
"""Check the two 32-lane endpoint replays against each other and V2 at 25 MHz."""

import argparse
import csv
import hashlib
import sys
from pathlib import Path

from stage import ENGINES


def compare(root, name, ref, summarize):
    path = name + ".jsonl"
    rows = summarize.rows(root / "sync" / path)
    if rows != summarize.rows(root / "phased" / path):
        raise ValueError(f"{name}: the two 32-lane endpoint logs differ")
    for row in rows:
        summarize.traffic(row, paired=True, streamed=True)
        assert row["banks"] == 1 and len(row["stats"]) == 64

    counts = [sum(col) for col in zip(*(r["stats"] for r in rows))]
    cycles = sum(r["cycles"] for r in rows)
    # Penzai resets once per process before the first timed operation. Only
    # the three text cases share a process in the original 16-lane replay.
    reset = 0 if name in ("bonsai8", "bonsai16") else 20
    if sum(counts[:32]) - cycles != reset:
        raise ValueError(
            f"{name}: run each speech trial separately, group Bonsai 1/8/16"
        )
    same = {
        "outputs": sum(r["m"] * r["n"] for r in rows),
        "weights": counts[32],
        "x": counts[33],
        "sw": counts[34],
        "sx": counts[35],
        "acc_reads": counts[45],
        "acc_writes": counts[46],
        "host_y": counts[47],
        "in_scale_reads": counts[49],
        "in_scale_writes": counts[50],
        "host": sum(counts[37:42]),
        "writes": counts[51],
        "all_grants": sum(counts[32:42]),
        "h2c_words": counts[43],
        "c2h_bytes": counts[44],
    }
    for key, value in same.items():
        if int(ref[key]) != value:
            raise ValueError((name, key, value, ref[key]))
    baseline = int(ref["cycles"])
    # Host traffic can overlap different phases in the faster design.
    # Check the measured time including changed SRAM stalls.
    delta = sum(
        int(ref[key]) - counts[i]
        for i, key in (
            (2, "acc_load"),
            (4, "sx_fetch"),
            (5, "sw_fetch"),
            (6, "mac"),
            (7, "scale"),
            (9, "acc_store"),
        )
    )
    assert baseline - cycles == delta
    assert counts[32] + counts[33] <= counts[6]
    return {
        "workload": name,
        "outputs_per_design": same["outputs"],
        "cycles16": baseline,
        "cycles32": cycles,
        "seconds16": baseline / 25e6,
        "seconds32": cycles / 25e6,
        "saved_pct": round(100 * (1 - cycles / baseline), 4),
        "mac16": ref["mac"],
        "mac32": counts[6],
        "scale16": ref["scale"],
        "scale32": counts[7],
        "operand_reads": counts[32] + counts[33],
        "sram_grants": same["all_grants"],
        "wire_bytes": 4 * counts[43] + counts[44],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root", type=Path, help="Directory containing sync and phased replay folders"
    )
    parser.add_argument("--silicon", type=Path, default=Path.cwd())
    parser.add_argument(
        "--primary", action="store_true", help="Only the 4 s speech and Bonsai trials"
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("Keep assertions enabled")
    for design, digest in ENGINES.items():
        engines = (args.root / design).glob("*.sv")
        if not any(
            hashlib.sha256(p.read_bytes()).hexdigest() == digest for p in engines
        ):
            raise ValueError(f"Missing expected {design} RTL in the replay build")
    base = args.silicon / "verification/benchmarks/systolic/paired"
    sys.path.insert(0, str(base / "replay"))
    import summarize

    with (base / "results.csv").open() as stream:
        ref = {
            r["workload"]: r
            for r in csv.DictReader(stream)
            if r["design"] == "streamed"
        }
    names = (
        ["conv_int4", "ffn_int4", "bonsai1", "bonsai8", "bonsai16"]
        if args.primary
        else sorted(ref)
    )
    assert len(names) == (5 if args.primary else 21)
    rows = [compare(args.root, name, ref[name], summarize) for name in names]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
