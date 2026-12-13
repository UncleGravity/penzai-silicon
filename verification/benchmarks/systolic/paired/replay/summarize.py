# SPDX-License-Identifier: Apache-2.0
"""Report projected time and grants for verified full endpoint replays."""

import argparse
import csv
import hashlib
import json
import sys
import tarfile
from pathlib import Path


def profiles(silicon):
    manifest = json.loads(
        (silicon / "verification/electrical/power/profiles.json").read_text()
    )
    with tarfile.open(
        silicon / "artifacts/releases/lean-dec9/inputs/power-profiles.tar.gz"
    ) as buf:
        for label in ("bank1b3", "bank3b1-highc"):
            fn = f"sram-{label}-3310mv-50ps.json"
            raw = buf.extractfile("profiles/" + fn).read()
            if hashlib.sha256(raw).hexdigest() != manifest[fn]["sha256"]:
                raise ValueError(fn)
            data = json.loads(raw)
            assert data["period_ns"] == 40 and data["high_ns"] == 23
            yield (
                label,
                {
                    k: v["profile_charge_pC"] * data["supply_V"]
                    for k, v in data["operations"].items()
                },
            )


def sram_mj(entry, p):
    """All sixteen byte memories clock, replacing four idle cycles per transfer."""
    grants = entry["all_grants"]
    writes = entry["writes"]
    reads = grants - writes
    idle = 16 * entry["cycles"] - 4 * grants
    assert 0 <= writes <= grants <= entry["cycles"]
    return round(
        (4 * reads * p["read"] + 4 * writes * p["write"] + idle * p["idle"]) / 1e9, 6
    )


def rows(p):
    values = [json.loads(line) for line in p.read_text().splitlines()]
    if len(values) != (7 if p.stem.startswith("bonsai") else 160):
        raise ValueError(f"Incomplete replay {p}")
    return values


def traffic(r, paired, streamed):
    """Cross-check counters per projection against the schedule, including tails."""
    m, n, k, tk, bits = (r[a] for a in ["m", "n", "k", "tk", "bits"])
    t = r["stats"]
    assert n % 16 == 0 and k % tk == 0 and tk in (128, 256)
    unique = (m + 1) // 2 if paired else m
    assert t[32:36] == [
        unique * n * k * bits // 32,
        m * n * k // 64,
        unique * n * k // 128,
        m * n * k // 1024,
    ], (t[32:36], m, n, k, tk, bits)
    spilled = (m // 2) * n if streamed else 0
    extra = spilled * (k // tk) * (tk // 32 - 1)
    assert t[45:47] == [m * n * (k // tk - 1) + extra, m * n * (k // tk) + extra]
    assert t[47:51] == [m * n, 0, spilled * (k // 32 - 1), spilled * (k // 32)]
    assert t[51] == sum(t[37:41]) + t[46]
    assert 4 * sum(t[37:41]) == r["written"] and 4 * t[47] == r["read"]
    assert t[36] == sum(t[45:47]) and t[41] == sum(t[47:49])


def summarize(path, reference):
    values = rows(path)
    if path.parent != reference:
        for sample, control in zip(values, rows(reference / path.name), strict=True):
            for key in (
                "name",
                "m",
                "n",
                "k",
                "tk",
                "bits",
                "tiles",
                "written",
                "read",
            ):
                if sample[key] != control[key]:
                    raise ValueError((path, key, sample[key], control[key]))
            assert sample["stats"][37:42] == control["stats"][37:42]
            assert sample["stats"][43:45] == control["stats"][43:45]
    for r in values:
        traffic(r, path.parent != reference, path.parent.name == "streamed")
    t = [sum(row) for row in zip(*(r["stats"] for r in values), strict=True)]
    clocks = sum(x["cycles"] for x in values)
    base = sum(x["cycles"] for x in rows(reference / path.name))
    assert sum(t[:32]) - clocks in (0, 20)
    assert t[45] + t[46] == t[36] and t[47] + t[48] == t[41]
    return {
        "design": path.parent.name,
        "workload": path.stem,
        "outputs": sum(r["m"] * r["n"] for r in values),
        "cycles": clocks,
        "seconds": round(clocks / 25e6, 8),
        "saved_pct": round(100 * (1 - clocks / base), 4),
        "mac": t[6],
        "scale": t[7],
        "sw_fetch": t[5],
        "sx_fetch": t[4],
        "acc_load": t[2],
        "acc_store": t[9],
        "weights": t[32],
        "x": t[33],
        "sw": t[34],
        "sx": t[35],
        "acc_reads": t[45],
        "acc_writes": t[46],
        "acc_grants": t[36],
        "host_y": t[47],
        "in_scale_reads": t[49],
        "in_scale_writes": t[50],
        "engine": sum(t[32:37]),
        "host": sum(t[37:42]),
        "all_grants": sum(t[32:42]),
        "writes": t[51],
        "h2c_words": t[43],
        "c2h_bytes": t[44],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "folders",
        type=Path,
        nargs="+",
        help="release first, followed by alternative replay directories",
    )
    p.add_argument("--silicon", type=Path, help="Read SRAM profiles from this release")
    a = p.parse_args()
    if not __debug__:
        p.error("Keep assertions enabled")
    energy = dict(profiles(a.silicon)) if a.silicon else {}
    writer = None
    for trial in a.folders:
        for file in sorted(trial.glob("*.jsonl")):
            entry = summarize(file, a.folders[0])
            for label, charge in energy.items():
                entry["sram_mj_" + label] = sram_mj(entry, charge)
            if writer is None:
                writer = csv.DictWriter(sys.stdout, entry.keys(), lineterminator="\n")
                writer.writeheader()
            writer.writerow(entry)
