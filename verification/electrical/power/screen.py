# SPDX-License-Identifier: Apache-2.0
"""Check saved split-supply extrema against the Shohin project screens."""

import argparse
import json
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[3] / "releases/gf180mcu/manifest.json"


def rails(name, core, io, *samples):
    if not (3.030 <= core[0] <= core[1] <= 3.600 and 3.000 <= io[0] <= io[1] <= 3.630
            and all(3.030 <= v <= 3.600 for v in samples)):
        raise ValueError(f"{name} outside rail screen or invalid extrema")


def check(data):
    cases = data["power_cases"]
    groups = {"normal-tracked-2500": 162, "normal-tracked-5000": 138,
              "read-tracked-2500": 12, "write-tracked-2500": 12,
              "compute-tracked-2500": 24}
    if sum(row["n"] for row in cases.values()) != sum(groups.values()):
        raise ValueError("Unexpected saved workload count")
    for prefix, count in groups.items():
        rows = [row for key, row in cases.items() if key.startswith(prefix)]
        if sum(row["n"] for row in rows) != count:
            raise ValueError(f"{prefix} expected {count} saved cases")
    for name, row in cases.items():
        rails(name, row["core"], row["io"], *row["feed"],
              row["sram_min"], row["rise_min"], row["fall_min"])
        if not 0 <= row["max_residual"] < 1e-7:
            raise ValueError(f"{name} solver residual")

    decks = data["nonlinear"]
    for name in ("trackedWH", "trackedHH8", "trackedHH625", "trackedRL", "tracked68"):
        row = decks[name]
        rails(name, (row["local_lo"], row["local_hi"]), (row["io_lo"], row["io_hi"]),
              row["sram_lo"], row["pair_hi"])
        if name in ("trackedWH", "trackedHH8", "trackedHH625"):
            if not row["io_ok"] or not 0 <= row["error_mV"] <= 0.35:
                raise ValueError(f"{name} receiver or grid integration failure")
    a, b = decks["trackedHH8"], decks["trackedHH625"]
    if (a["step_ps"], b["step_ps"]) != (8, 6.25):
        raise ValueError("Missing high-supply write refinement")
    for key in ("local_lo", "local_hi", "pair_hi", "io_hi"):
        if abs(a[key] - b[key]) > 0.001:
            raise ValueError(f"High-supply write {key} changed by more than 1 mV")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, nargs="?", default=MANIFEST)
    data = json.loads(parser.parse_args().manifest.read_text())
    check(data)
    print("Saved simulation screens only. No PCB qualification or fresh rail simulation.")
    for prefix, label in (("normal-tracked-2500", "25 MHz ±0.25%"),
                          ("normal-tracked-5000", "25 MHz ±0.50%"),
                          (("compute-", "write-", "read-"), "12.5 MHz ±0.25%")):
        rows = [r for name, r in data["power_cases"].items() if name.startswith(prefix)]
        print(f"{label:16}  {sum(r['n'] for r in rows):3} cases  "
              f"core min {min(r['core'][0] for r in rows):.4f} V  "
              f"I/O max {max(r['io'][1] for r in rows):.4f} V")
    peak = max(data["nonlinear"][key]["io_hi"] for key in ("trackedHH8", "trackedHH625"))
    print(f"Detailed high-bias write, I/O peak {peak:.5f} V, "
          f"{1000*(3.63-peak):.2f} mV below the project ceiling.")
