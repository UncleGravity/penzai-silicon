# SPDX-License-Identifier: Apache-2.0
"""Reweight the controller's sampled jobs by exact K32 bundle counts."""

import argparse
import csv
from pathlib import Path

HZ = 25_000_000


def records(path):
    with path.open() as f:
        for row in csv.DictReader(f):
            yield {
                key: int(value) if key not in ("workload", "audio_s") else value
                for key, value in row.items()
            }


def replay(meta, log):
    jobs = iter(records(log))
    mac = weights = inputs = drain = terms = 0.0
    maximum = group = 0
    for stratum in records(meta):
        n, q4 = stratum["rows"], stratum["q4"]
        factor = stratum["count"] / stratum["samples"]
        for _ in range(stratum["samples"]):
            offset = 0
            while offset < n:
                r = next(jobs)
                assert (r["group"], r["offset"], r["q4"]) == (group, offset, q4)
                assert r["inputs"] == 8 * r["rows"] and r["weights"] == 32 * (1 + q4)
                assert (
                    r["cycles"] == r["mac"] + r["drain"]
                    and r["drain"] == 16 * r["rows"]
                )
                assert 1 <= r["rows"] <= n - offset
                maximum = max(maximum, r["rows"])
                mac += r["mac"] * factor
                weights += r["weights"] * factor
                inputs += r["inputs"] * factor
                drain += r["drain"] * factor
                terms += r["rows"] * 32 * (1 + q4) * factor
                offset += r["rows"]
            group += 1
    assert next(jobs, None) is None
    return (
        round(mac),
        round(weights),
        round(inputs),
        round(drain),
        round(terms),
        maximum,
    )


def score(meta, base, root, variants):
    """Keep the existing 23-cycle scaler charge per 16 outputs, including 16 issue slots."""
    name = meta.stem
    anchor = None
    for variant in variants:
        mac, w, x, drain, unshared, depth = replay(meta, root / variant / meta.name)
        if anchor is None:
            anchor = mac
        assert unshared == base["weight_reads"] and x == base["input_reads"]
        assert 23 * drain == 16 * base["scaler"]
        # Matched difference cancels the standalone controller's change in FIFO
        # scheduling. Second sensitivity replaces MAC_RUN entirely, charging one
        # extra clock per host grant that overlapped MAC_RUN in the released RTL.
        delta = base["clocks"] + mac - anchor
        replacement = base["clocks"] - base["mac"] + mac + base["host_in_mac"]
        spill = (
            base["fp32_4row_spill"]
            if depth >= 3
            else base["fp32_2row_spill"]
            if depth == 2
            else 0
        )
        yield {
            "workload": name,
            "variant": variant,
            "mac": mac,
            "drain": drain,
            "weight_reads": w,
            "input_reads": x,
            "reduction_pct": round(100 * (1 - (w + x) / (unshared + x)), 3),
            "release_s": base["clocks"] / HZ,
            "matched_s": delta / HZ,
            "replacement_s": replacement / HZ,
            "spill_grants": spill,
            "matched_serial_spill_s": (delta + spill) / HZ,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vectors", type=Path, required=True)
    p.add_argument("--logs", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--release", type=Path, default=Path(__file__).with_name("release_cycles.csv")
    )
    p.add_argument(
        "variants",
        nargs="+",
        help="matched baseline directory first, then alternatives",
    )
    a = p.parse_args()
    if a.variants[0] != "baseline" or not __debug__:
        p.error("Specify baseline first and keep Python assertions enabled")
    ref = {r["workload"]: r for r in records(a.release)}
    with a.out.open("w", newline="") as f:
        writer = None
        for folder in ("rtl", "more"):
            for meta in sorted((a.vectors / folder).glob("*.csv")):
                for row in score(meta, ref[meta.stem], a.logs, a.variants):
                    if writer is None:
                        writer = csv.DictWriter(
                            f, fieldnames=row.keys(), lineterminator="\n"
                        )
                        writer.writeheader()
                    writer.writerow(row)
        if writer is None:
            p.error("no input metadata")


if __name__ == "__main__":
    main()
