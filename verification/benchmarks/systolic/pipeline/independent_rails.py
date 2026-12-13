# SPDX-License-Identifier: Apache-2.0
"""Vary both regulated rails independently for each package assumption on a single-read pipeline."""

import argparse
import csv
import sys
from contextlib import nullcontext
from functools import partial
from itertools import product
from pathlib import Path
from unittest.mock import patch

import rail_fixture
import supply
from core import LAYOUT, OUT, digest, read
from models import verify_models
from split_supply import separate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dual"))
import return_window as output

CASES = (
    "q8-step",
    "q8-step_b1-write-mac",
    "q8-step_b1-write-fp",
    "q2_tile256",
    "q4_tile256",
    "q2_tile256_b0-read-mac",
    "q4_tile256_b0-read-mac",
    "q8-readback",
)


def tests(case):
    if case == "q8-readback":
        return [
            (f"return-{launch}", index)
            for launch in ("ff-data", "ff-grouped")
            for index in range(4)
        ]
    return [("routed", i) for i in range(4)] + (
        [("aligned", 2)] if case.startswith("q8") else []
    )


def check(case, run):
    layout = digest(LAYOUT / "chip_top.def")
    gates = digest(LAYOUT / "chip_top.pnl.v")
    for package, core, io in product(
        ("short-low", "short-high"), (3.4228, 3.4572), (3.2835, 3.3165)
    ):
        key = f"split-{core:.6f}-{io:.6f}-coupled-{package}"
        match = (core, io) == output.split_bias(package)
        rows = []
        with (
            patch.dict(rail_fixture.VOLTAGE, {package: core}),
            separate() if run else nullcontext(),
        ):
            packet = supply.impulses
            if case == "q8-readback":
                packet = partial(output.returns, io_dc=io)
                if run and not match:
                    for bit in output.BITS:
                        output.pulse(bit, package, io)
            for launch, index in tests(case):
                if run and not match:
                    supply.solve(
                        case, index, package, launch, packet_source=packet, io_dc=io
                    )
                report = read(OUT / case / f"{key}-{launch}-{index}-5ps/rail.json")
                assert (report["layout"], report["netlist"]) == (layout, gates)
                assert report["case"] == case and report["step_ps"] == 5
                assert (report["scenario"], report["skew"], report["index"]) == (
                    package,
                    launch,
                    index,
                )
                assert (
                    abs(report["dc_V"] - core) < 1e-8
                    and abs(report["io_dc_V"] - io) < 1e-8
                )
                assert (
                    report["residual"] < 1e-7
                    and report["max_iteration_error_V"][-1] < 1e-5
                )
                rows.append(report)
        record = {
            "work": case,
            "wire": "Cu" if package == "short-high" else "Au",
            "core_V": core,
            "io_V": io,
            "windows": len(rows),
        }
        for field in (
            "rise_min_V",
            "fall_min_V",
            "min_V",
            "max_V",
            "min_sram_V",
            "io_min_V",
            "io_max_V",
        ):
            measure = max if "max" in field else min
            record[field] = round(measure(r[field] for r in rows), 6)
        yield record


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--run",
        nargs="+",
        choices=CASES,
        help="Compute extra cases after the original split screens",
    )
    a = p.parse_args()
    if not __debug__:
        p.error("Enable assertions")
    if a.run:
        verify_models()
        supply.calibration()
    rows = [r for case in (a.run or CASES) for r in check(case, bool(a.run))]
    if not a.run:
        writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
