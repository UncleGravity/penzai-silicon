# SPDX-License-Identifier: Apache-2.0
"""Run the two-regulator sensitivity with independent source voltages."""

import argparse
from unittest.mock import patch

import rail_fixture
import supply
from models import verify_models

from split_supply import separate


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "cases", nargs="+", help="Captured windows prepared as for supply.py"
    )
    p.add_argument(
        "--core",
        type=float,
        default=3.44,
        help="Nominal core source before the coil, V",
    )
    p.add_argument(
        "--io", type=float, default=3.30, help="Nominal I/O source before the coil, V"
    )
    p.add_argument(
        "--guard-mv",
        type=float,
        default=0.0,
        help="Extra source variation beyond ±0.5%%",
    )
    p.add_argument(
        "--endpoints", nargs="+", choices=("low", "high"), default=["low", "high"]
    )
    p.add_argument("--indices", nargs="+", type=int, choices=range(4), default=[2])
    p.add_argument("--skew", choices=("routed", "aligned"), default="routed")
    p.add_argument(
        "--currents", action="store_true", help="Retain branch-current traces"
    )
    args = p.parse_args()
    if not (
        3.0 < args.core < 3.6 and 3.0 < args.io < 3.63 and 0 <= args.guard_mv <= 100
    ):
        p.error("Expected nominal rail voltages and non-negative extra guard in mV")
    verify_models()
    supply.calibration()
    with separate():
        for endpoint in args.endpoints:
            label = "short-" + endpoint
            sign = 1 if endpoint == "high" else -1
            core, io = (
                v + sign * (0.005 * v + 0.001 * args.guard_mv)
                for v in (args.core, args.io)
            )
            with patch.dict(rail_fixture.VOLTAGE, {label: core}):
                for case in args.cases:
                    for index in args.indices:
                        supply.solve(
                            case,
                            index,
                            label,
                            args.skew,
                            keep_currents=args.currents,
                            io_dc=io,
                        )


if __name__ == "__main__":
    main()
