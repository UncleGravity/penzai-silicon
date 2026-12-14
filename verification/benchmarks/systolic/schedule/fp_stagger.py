# SPDX-License-Identifier: Apache-2.0
"""Shift the scaler's two current ports, keeping the original logic, SRAM and pad events."""

import argparse
import csv
from functools import partial
from pathlib import Path
from unittest.mock import patch

import numpy as np
import rail_fixture
import supply
from core import LAYOUT, read
from cycle_power import CASES, pulses
from network import loads
from split_supply import separate


def moved(shift_ps):
    """Wrap the 5 ps solver input. Negative means an earlier clock at both edges."""
    reports = read(LAYOUT / "phase-gates/phase-gates.json")
    (gate,) = {c["phases"]["fp"]["gate"].split("/")[0] for c in reports["corners"]}
    assert reports["passed"] and len(reports["corners"]) == 9

    def shifted(case, index, step, mesh):
        q = loads(case, index, step, mesh)
        if not shift_ps:
            return q
        assert step == 5 and not shift_ps % step and abs(shift_ps) <= 500
        n = shift_ps // step
        for kind in ("clock", "registers"):
            col = list(mesh["labels"]).index(f"{kind}:{gate}")
            wave = q[:, col].reshape(5, -1)
            # The cut is in a quiet gap. No charge may cross into the next cycle.
            assert np.abs(wave[:, : abs(n)]).max() < 1e-4
            assert np.abs(wave[:, -abs(n) :]).max() < 1e-4
            before = wave.sum(axis=1)
            wave[:] = np.roll(wave, n, axis=1)
            np.testing.assert_allclose(wave.sum(axis=1), before, rtol=1e-12, atol=1e-10)
        return q

    return shifted


def screen(case, shifts, out, nominal, extra, mean_logic=False, tolerance=0.005):
    wave = None if mean_logic else pulses(case)
    skew = "aligned" if case.startswith("q8") else "routed"
    samples = [("short-high", sign, 3.3165, skew, 2) for sign in (-1, 1)]
    if case == "q8-readback":
        import return_window

        samples = [
            (wire, sign, io, "return-ff-data", index)
            for index in range(4 if extra else 1)
            for wire, sign, io in [("short-low", -1, 3.2835), ("short-high", 1, 3.3165)]
        ]
    elif extra:
        samples += [
            ("short-low", -1, 3.2835, skew, 2),
            ("short-high", 1, 3.2835, "routed", 0),
        ]
    for delay in shifts:
        for wire, sign, io, launch, index in samples:
            core = round(nominal * (1 + sign * tolerance), 6)
            dest = out / f"{case}-{delay}-{wire}-{core}-{launch}-{index}"
            with (
                patch.object(supply, "loads", moved(delay)),
                patch.dict(rail_fixture.VOLTAGE, {wire: core}),
            ):
                source = supply.impulses
                if case == "q8-readback":
                    for bit in return_window.BITS:
                        folder = return_window.pulse_folder(bit, wire, io)
                        if not (folder / "pulse.npz").is_file():
                            return_window.pulse(bit, wire, io)
                    source = partial(return_window.returns, io_dc=io)
                supply.solve(
                    case,
                    index,
                    wire,
                    launch,
                    io_dc=io,
                    result_dir=dest,
                    logic_a=wave,
                    packet_source=source,
                )
            r = read(dest / "rail.json")
            assert r["residual"] < 1e-7 and r["max_iteration_error_V"][-1] < 1e-5
            yield dict(
                case=case,
                shift_ps=delay,
                wire="Cu" if wire == "short-high" else "Au",
                core_V=core,
                io_V=io,
                launch=launch,
                index=index,
                **{
                    k: round(r[k], 6)
                    for k in (
                        "rise_min_V",
                        "fall_min_V",
                        "min_V",
                        "max_V",
                        "min_sram_V",
                        "worst_ns",
                    )
                },
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", nargs="*", default=CASES)
    p.add_argument("--shifts", nargs="+", type=int, default=[0, -250, -350])
    p.add_argument("--nominal", type=float, default=3.446)
    p.add_argument(
        "--tolerance-pct",
        type=float,
        default=0.5,
        help="Total core source tolerance in percent",
    )
    p.add_argument(
        "--extra",
        action="store_true",
        help="Add low Au and routed high Cu writes, or all four SRAM profiles for readback",
    )
    p.add_argument(
        "--mean-logic",
        action="store_true",
        help="Match the original readback logic profile",
    )
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if (
        not __debug__
        or not 0 < args.tolerance_pct <= 1.0
        or not 3.02 < args.nominal < 3.58
    ):
        p.error("Keep assertions enabled and a valid core setpoint")
    supply.verify_models()
    supply.calibration()
    args.out.mkdir(parents=True)
    with separate(), (args.out / "summary.csv").open("w") as f:
        writer = None
        for case in args.cases:
            for row in screen(
                case,
                args.shifts,
                args.out,
                args.nominal,
                args.extra,
                args.mean_logic,
                args.tolerance_pct * 0.01,
            ):
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
