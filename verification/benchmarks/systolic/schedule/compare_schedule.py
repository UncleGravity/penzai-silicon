# SPDX-License-Identifier: Apache-2.0
"""Compare host arbitration on identical Penzai inputs and projection results."""

import argparse
import csv
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "pipeline"))
import compare_pipeline
from summarize import rows, traffic


def trial(path, reference):
    values = rows(path)
    for item, gold in zip(values, reference, strict=True):
        assert re.fullmatch("[0-9a-f]{64}", item["sha256"])
        for key in ("sha256", "name", "bits", "m", "n", "k", "tk", "tiles", "written", "read"):
            if item[key] != gold[key]:
                raise ValueError((path, item["name"], key))
        traffic(item, paired=True, streamed=False)
        t, baseline = item["stats"], gold["stats"]
        assert item["banks"] == 1 and len(t) == 64
        assert t[32:42] == baseline[32:42] and t[43:52] == baseline[43:52]
        assert t[55] + t[56] <= t[53] <= t[58] <= t[52] <= t[37]
        assert t[57] <= t[52] and t[63] <= t[62] <= t[61] <= t[43]
        if item["tk"] == 256:
            assert t[52] == 0 and gold["cycles"] == item["cycles"]
    t = [sum(x) for x in zip(*(item["stats"] for item in values), strict=True)]
    clocks = sum(item["cycles"] for item in values)
    ref = sum(item["cycles"] for item in reference)
    return {
        "case": path.stem,
        "policy": path.parent.name,
        "clocks": clocks,
        "seconds": clocks / 25e6,
        "change_pct": round(100 * (clocks / ref - 1), 4),
        "outputs": sum(item["m"] * item["n"] for item in values),
        "wire_bytes": 4 * t[43] + t[44],
        "sram_grants": sum(t[32:42]),
        "weight_words": t[37],
        "busy_writes": t[52],
        "pending_writes": t[54],
        "scaling_writes": t[53],
        "scaling_meta_writes": t[55],
        "scaling_mac_writes": t[56],
        "adjacent_writes": t[57],
        "stalled_clocks": t[59],
        "max_stall": max(item["stats"][60] for item in values),
        "busy_ingress": t[61],
        "pending_or_scaling_ingress": t[62],
        "scaling_meta_ingress": t[63],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument(
        "--all",
        action="store_true",
        help="All nine speech clips and three text cases for Guard and Quiet",
    )
    a = p.parse_args()
    if not __debug__:
        p.error("Use normal Python to enable checks")
    source = "extended.csv" if a.all else "primary.csv"
    with (compare_pipeline.HERE / source).open() as table:
        gold = {v["workload"]: v for v in csv.DictReader(table) if v["design"] == "guard"}
    if a.all:
        cases = sorted(gold)
        assert len(cases) == 21 and set(compare_pipeline.PRIMARY) <= gold.keys()
        policies = ("guard", "quiet")
    else:
        cases = compare_pipeline.PRIMARY
        policies = ("guard", "serial", "quiet", "meta", "early")
    output = []
    for case in cases:
        reference = rows(a.root / "guard" / (case + ".jsonl"))
        assert sum(item["cycles"] for item in reference) == int(gold[case]["cycles"])
        for policy in policies:
            result = trial(a.root / policy / (case + ".jsonl"), reference)
            assert result["wire_bytes"] == int(gold[case]["wire_bytes"])
            assert result["outputs"] == int(gold[case]["outputs"])
            assert result["sram_grants"] == int(gold[case]["grants"])
            if policy == "serial":
                assert result["busy_writes"] == 0
            if policy in ("quiet", "early", "meta"):
                assert result["scaling_meta_writes"] == 0
            if policy in ("early", "quiet"):
                assert result["pending_writes"] == result["scaling_writes"] == 0
            output.append(result)
    writer = csv.DictWriter(sys.stdout, fieldnames=output[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(output)
