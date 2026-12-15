# SPDX-License-Identifier: Apache-2.0
"""Sweep split sources, wires, SRAM profiles and both metal models on powered captures."""

import argparse
import os
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from unittest.mock import patch

import guard
import network
import rails
import return_paths
import return_window
import supply
from core import BASE, LAYOUT, OUT, digest, read, write

MODE = os.environ.get("SLOW_MODE", "normal")


def paths(case, bus, fast_log):
    info = read(OUT / case / "return-paths.json")
    assert info["trace"] == digest(BASE / case / "high-activity.vcd")
    assert info["netlist"] == digest(LAYOUT / "chip_top.pnl.v")
    return_paths.verify_trace(case, bus)
    return {int(i): row for i, row in info["corners"]["min"]["offset_ramp_ns"].items()}


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", choices=("r", "w", "rw", "wr"))
    p.add_argument("--baseline", action="store_true")
    p.add_argument("--paths", action="store_true", help="Extract register-to-pad launch times once")
    p.add_argument(
        "--overlap",
        action="store_true",
        help="Use simultaneous serial metadata, scaling and MAC activity",
    )
    p.add_argument("--peak", action="store_true", help="Use the peak toggle Q8 write window")
    p.add_argument("--part", type=int, default=0)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--control", action="store_true")
    p.add_argument("--small", action="store_true")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--nominal", type=float, default=3.43)
    p.add_argument("--only", nargs="+")
    p.add_argument("--abut", type=Path)
    p.add_argument(
        "--fill-corner",
        choices=("slow", "fast"),
        help="Vary only the abutted filler model",
    )
    args = p.parse_args()
    if not __debug__ or not 0 <= args.part < args.jobs or (args.control and args.small):
        p.error(
            "Keep assertions enabled, use a zero-based worker index and select at most one fill constraint"
        )
    if args.fill_corner and not args.abut:
        p.error("A filler corner needs the abutted-row measurements")
    if args.overlap and MODE != "compute":
        p.error("Overlap requires serial compute")
    if args.peak and (MODE != "normal" or args.cases != "w" or args.baseline):
        p.error("The peak window needs a new 25 MHz write capture")
    if MODE != "normal" and (
        args.baseline
        or MODE not in ("read", "compute", "write")
        or args.cases != ("r" if MODE == "read" else "w")
    ):
        p.error("Use r for serial readback and w for the separate compute and write captures")
    if args.jobs > 1 and "r" in args.cases:
        # Prepare once before splitting reads between workers. Never race pulse generation.
        import rail_fixture

        for wire, factor, voltage in product(
            ("short-high", "short-low"), (0.995, 1.005), (3.2835, 3.3165)
        ):
            if (factor == 0.995) != (voltage == 3.2835):
                continue
            with patch.dict(rail_fixture.VOLTAGE, {wire: round(args.nominal * factor, 6)}):
                if any(
                    not (return_window.pulse_folder(bit, wire, voltage) / "pulse.npz").is_file()
                    for bit in return_window.BITS
                ):
                    p.error(
                        "Run the read sweep with one worker first to prepare the return pad pulses"
                    )
    if args.paths:
        assert not args.baseline and "r" in args.cases
        _, bus = return_window.events(rails.READ)
        return_paths.data_launch(rails.READ, bus, "ff-data", return_window.fast_log)
        return
    with ExitStack() as st:
        if args.baseline:
            st.enter_context(guard.fixture())
        else:
            supply.verify_models()
            supply.calibration()
            st.enter_context(patch.object(return_paths, "paths", paths))
        # The routed gates are already present. Do not apply hypothetical savings.
        st.enter_context(patch.object(rails, "demand", lambda trial, *a: network.loads(*a)))
        if MODE != "normal":
            from slow_power import configure

            configure(st, MODE, args.overlap)
        at = OUT / ("scan" if args.nominal == 3.43 else f"scan-{args.nominal:g}")
        if args.overlap:
            at = at.parent / (at.name + "-overlap")
        if args.peak:
            st.enter_context(patch.object(rails, "WRITE", "q8-step"))
            at = at.parent / (at.name + "-peak")
        if args.abut:
            from abut import setup

            setup(st, args.abut, args.fill_corner)
            suffix = "-abut" + (f"-{args.fill_corner}" if args.fill_corner else "")
            at = at.parent / (at.name + suffix)
        targets = ["control"] if args.control else ["fill4"] if args.small else ["control", "fill4"]
        primary = [
            "rlo-Au-0-hot",
            "whi-Cu-2-base",
            "wlo-Cu-2-hot",
            "rhi-Cu-0-base",
            "rhi-Au-0-base",
            "whi-Au-0-base",
        ]
        endpoints = []
        for case, ep, wire, index, model in product(
            args.cases, ("lo", "hi"), ("Au", "Cu"), range(4), ("hot", "base")
        ):
            endpoint = f"{case}{ep}-{wire}-{index}-{model}"
            if args.quick and endpoint not in primary:
                continue
            if args.only and endpoint not in args.only:
                continue
            endpoints.append(endpoint)
        if not endpoints or (args.only and set(args.only) != set(endpoints)):
            p.error("No matching endpoint, or incompatible endpoint filters")
        endpoints.sort(key=lambda ep: primary.index(ep) if ep in primary else 99)
        jobs = list(product(endpoints, ("fixed", "fit"), targets))
        for ep, model, name in jobs[args.part :: args.jobs]:
            out = at / model
            dest = out / name / ep
            if (dest / "checked.json").exists():
                old = read(dest / "checked.json")
                assert old["netlist"] == digest(LAYOUT / "chip_top.pnl.v") and old["mode"] == MODE
                assert read(dest / "rail.json")["layout"] == digest(LAYOUT / "chip_top.def")
                continue
            print(MODE, model, name, ep, flush=True)
            r = rails.run(name, ep, out, nominal=args.nominal, lossy=model == "fit")
            rail = read(dest / "rail.json")
            for k in (
                "mean_core_mA",
                "min_logic_V",
                "worst_xy_um",
                "commands",
                "residual",
                "max_iteration_error_V",
                "netlist",
            ):
                if k in rail:
                    r[k] = rail[k]
            r.update(mode=MODE, model=model)
            write(dest / "checked.json", r)


if __name__ == "__main__":
    run()
