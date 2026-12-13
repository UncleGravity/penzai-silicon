# SPDX-License-Identifier: Apache-2.0
"""Compare five-cycle mean and per-cycle switching on powered split-supply captures."""

import argparse
import csv
from itertools import product
from pathlib import Path
from unittest.mock import patch

import numpy as np
import rail_fixture
import supply
from core import BASE, RISE_NS, ir, power_activity, read, write
from split_supply import separate

CASES = (
    "q8-step_b1-write-fp",
    "q8-step_b1-write-snapshot",
    "q8-step_meta-fp-mac",
    "q2_tile256_meta-fp-mac",
    "q4_tile256_meta-fp-mac",
)


def pulses(case):
    """Keep cell energies and nominal extracted delays, assign transitions to VCD cycles."""
    src = BASE / case
    report = read(src / "transient-ir-report.json")
    vcd = src / "high-activity.vcd"
    trace = power_activity.measure_clocks(vcd)
    assert trace["cycles"] == 5 and report["step_ps"] == 5
    times, ref = ir.power_edges._arrivals((src / "busy-edges.log").read_text())
    mw = report["logic_edges"]["peak_mw"]
    bins = ir.power_edges._histogram(
        vcd, src / "high-activity-cells.rpt", times, ref, mw, trace["cells"], by_cycle=True
    )
    # Histogram weights sum to one over the full 200 ns window.
    charge = mw * 1e-3 * 200e-9 * report["core_current_scale"] / 3.3
    t = np.arange(8000) * 5e-12
    wave = np.zeros((5, len(t)))
    for (cycle, offset), weight in bins:
        center = (RISE_NS + offset) * 1e-9
        width = 0.7e-9 if offset >= 23 else 0.8e-9
        wave[cycle] += ir.gaussian_pulse(t, center, width, weight * charge)
    assert np.isclose(wave.sum() * 5e-12, charge, rtol=1e-9, atol=0)
    return wave


def compare(case, core, out, tolerance=0.005, grid=False):
    wave = pulses(case)
    (out / case).mkdir()
    write(out / case / "logic_mA.json", (wave.mean(axis=1) * 1000).tolist())
    # Adverse source and package combinations from the single-read Q8 scan.
    skew = "aligned" if case.startswith("q8") else "routed"
    low, high = core * (1 - tolerance), core * (1 + tolerance)
    if grid:
        samples = product(
            ("Au", "Cu"), (low, high), (3.2835, 3.3165), ("aligned", "routed"), range(4)
        )
    else:
        samples = (
            ("Au", low, 3.2835, skew, 2),
            ("Cu", low, 3.3165, skew, 2),
            ("Cu", high, 3.3165, skew, 2),
            ("Cu", high, 3.2835, "routed", 0),
        )
    for wire, volts, io, launch, index in samples:
        package = "short-low" if wire == "Au" else "short-high"
        row = {
            "case": case,
            "wire": wire,
            "core_V": round(volts, 6),
            "io_V": io,
            "skew": launch,
            "index": index,
        }
        with patch.dict(rail_fixture.VOLTAGE, {package: volts}):
            for label, logic in (("mean", None), ("cycle", wave)):
                if grid and label == "mean":
                    continue
                dest = out / case / f"{wire}-{volts:.6f}-{io:.6f}-{launch}-{index}-{label}"
                supply.solve(case, index, package, launch, io_dc=io, result_dir=dest, logic_a=logic)
                result = read(dest / "rail.json")
                assert result["residual"] < 1e-7 and result["max_iteration_error_V"][-1] < 1e-5
                for field in ("rise_min_V", "fall_min_V", "max_V", "min_sram_V"):
                    row[f"{label}_{field}"] = round(result[field], 6)
        yield row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", nargs="+", choices=CASES)
    p.add_argument("--core", type=float, default=3.44, help="Nominal core source in V")
    p.add_argument("--tolerance-pct", type=float, default=0.5, help="Core tolerance in percent")
    p.add_argument("--grid", action="store_true", help="Per-cycle only, 64 combinations per case")
    p.add_argument("--out", type=Path, required=True, help="Fresh comparison directory")
    a = p.parse_args()
    if not __debug__ or not 3.0 < a.core < 3.6 or len(set(a.cases)) != len(a.cases):
        p.error(
            "Keep assertions enabled, select distinct cases and a nominal core rail in (3, 3.6) V"
        )
    tolerance = a.tolerance_pct * 0.01
    low, high = (round(a.core * (1 + sign * tolerance), 6) for sign in (-1, 1))
    if not 3.0 < low < high < 3.6:
        p.error("Keep distinct source endpoints within (3, 3.6) V")
    supply.verify_models()
    supply.calibration()
    a.out.mkdir(parents=True)
    with separate(), (a.out / "summary.csv").open("w") as f:
        writer = None
        for case in a.cases:
            for row in compare(case, a.core, a.out, tolerance, a.grid):
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    main()
