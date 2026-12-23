# SPDX-License-Identifier: Apache-2.0
"""Run projection checks with the paired Penzai runtime and Shohin RTL."""
import argparse
from functools import partial

from . import OUT
from .core.report import verify
from .penzai.capture import HOST, build_host
from .shohin import bridge, schedule
from .tests import controls, projections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tier = parser.add_mutually_exclusive_group()
    tier.add_argument("--quick", action="store_true", help="two CPU/RTL projections and their schedules")
    tier.add_argument("--controls", action="store_true", help="sweep shapes and inject faults into test copies")
    args = parser.parse_args()

    steps = {"lean": schedule.prepare_schedule}
    if not args.quick:
        steps.update(controller=bridge.controller, policies=bridge.policies,
                     unpacker=bridge.unpack, accumulator=bridge.engine)
    if args.controls:
        steps.update(controller_faults=controls.controller, circuit_faults=controls.circuits,
                     unpacker_faults=controls.unpack, accumulator_faults=controls.engine,
                     prepare_tiler_faults=controls.tiler_sources)
    steps["build"] = partial(build_host, args.controls)
    if args.quick:
        steps["projections"] = projections.quick
    else:
        steps["chains"] = partial(projections.chains, HOST / "chain", args.controls)
        steps["projections"] = partial(projections.replay, args.controls)
    name = "quick" if args.quick else "stress" if args.controls else "standard"
    verify(OUT / "report.json", name, steps)
    print(f"Checks passed. Logs and traces in {OUT}")


if __name__ == "__main__":
    main()
