# SPDX-License-Identifier: Apache-2.0
"""Drive the distributed core grid and nonlinear receivers with actual banked activity."""

import argparse
from dataclasses import replace
from unittest.mock import patch

import currents
import cycle_spice
import rails
import supply
from core import OUT


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", choices=("low", "high"))
    p.add_argument("fill", choices=("control", "fill4"))
    p.add_argument("--index", type=int, choices=range(4), default=2)
    p.add_argument("--base-metal", action="store_true")
    p.add_argument("--refine", action="store_true", help="Repeat separately at 6.25 ps")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--report", action="store_true")
    mode.add_argument(
        "--currents", action="store_true", help="Extract currents from a completed burst"
    )
    args = p.parse_args()
    if not __debug__:
        p.error("Enable assertions")
    dc = 3.41285 if args.source == "low" else 3.44715
    kind = "base" if args.base_metal else "hot"
    key = f"banked-{args.fill}-{args.source}-{kind}"
    if args.index != 2:
        key += f"-i{args.index}"
    if args.refine:
        key = "alt-" + key
    trial = rails.TRIALS[args.fill]
    if args.base_metal:
        trial = replace(trial, grid=trial.grid / 1.28)
    inputs = supply.inputs

    def routed(case):
        mesh, meta, report = inputs(case)
        rails.change_mesh(mesh, trial)
        return mesh, meta, report

    if args.currents:
        # Recover on the exact grid used to build this deck. terminal_response
        # checks the original mesh and load hash before evaluating any currents.
        response = currents.terminal_response

        def recover(dest, mesh, *args):
            rails.change_mesh(mesh, trial)
            return response(dest, mesh, *args)

        with patch.object(currents, "terminal_response", recover):
            currents.recover(OUT / "calibration/runs" / key, step_ps=5)
        return

    # Copper wires, high I/O rail, selected SRAM profile and aligned host transitions.
    with (
        patch.object(supply, "inputs", routed),
        patch.dict(cycle_spice.ENDPOINTS, {key: (dc, 3.3165, True, args.index)}),
    ):
        # The higher-bias mixed-cap profile 0 case hits a minimum timestep
        # at 92 ns on the standard 12 ps deck. Keep the same circuit, loads
        # and replay tolerance with the tighter transient settings.
        if args.refine:
            cycle_spice.run(key, args.report, step_ps=6.25, minbreak_ps=0.75)
        elif key == "banked-control-high-base-i0":
            cycle_spice.run(key, args.report, step_ps=10.0, minbreak_ps=0.75)
        else:
            cycle_spice.run(key, args.report)


if __name__ == "__main__":
    main()
