# SPDX-License-Identifier: Apache-2.0
"""Run the two-way package model with the selected schedule or FP clock offset."""

import argparse
from unittest.mock import patch

import cycle_spice
import nonlinear
import split_supply
from core import BASE, read
from fp_stagger import moved
from replay import current_events


def run(name, report=False):
    end = name.rsplit("-", 1)[1]
    with patch.dict(cycle_spice.ENDPOINTS, {name: cycle_spice.ENDPOINTS[f"trim-{end}"]}):
        if name.startswith("fp350-"):
            with patch.object(nonlinear, "loads", moved(-350)):
                cycle_spice.run(name, report=report)
            return
        assert name in ("deferred-min", "early-min", "handoff-min")
        parent = "q8-step_early" if name == "early-min" else "q8-step_quiet"
        case = parent + ("_meta-fp-mac" if name != "handoff-min" else "_b1-write-snapshot")
        meta = read(BASE / case / "activity.json")
        assert meta["write_policy"] == parent.split("_")[1]
        assert meta["sram_commands"].count([1, "write"]) == (0 if name != "handoff-min" else 5)
        with (
            patch.dict(nonlinear.PRIMARY_CAPTURE, {case: parent}),
            patch.object(nonlinear, "WRITE", case),
        ):
            if name != "handoff-min":
                assert nonlinear.quiet_data(case, current_events(case)) == dict.fromkeys(
                    range(32), 0 if name == "early-min" else 1
                )
            trial = split_supply.trial

            def checked_trial(*args, **kwargs):
                # A 12 ps step underflows at 33.866 ns on the held-low input.
                # Keep the same bias, source, physical loads and error tests.
                if name == "early-min":
                    kwargs.update(step=6.25, minbreak=0.75)
                return trial(*args, **kwargs)

            with patch.object(split_supply, "trial", checked_trial):
                cycle_spice.run(name, report=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "name", choices=["deferred-min", "early-min", "handoff-min", "fp350-min", "fp350-max"]
    )
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    run(args.name, args.report)
