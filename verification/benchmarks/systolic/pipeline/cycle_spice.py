# SPDX-License-Identifier: Apache-2.0
"""Replay adverse Q8 write cases using the original five switching cycles."""

import argparse
from unittest.mock import patch

import nonlinear
import numpy as np
import split_supply
from core import read
from cycle_power import pulses

# Copper package, aligned launches and early bank clocks for the dip.
# The peak uses the routed launches, lower I/O voltage and a different SRAM profile.
ENDPOINTS = {
    "cycle-min": (3.4228, 3.3165, True, 2),
    "cycle-max": (3.4572, 3.2835, False, 0),
    # Alternative 3.446 V setpoint, same ±0.5% source budget.
    # The dedicated gate shifts the highest screened peak to the aligned burst.
    "trim-min": (3.42877, 3.3165, True, 2),
    "trim-max": (3.46323, 3.3165, True, 2),
}


def run(name, report=False, *, step_ps=12, minbreak_ps=0.5):
    dc, io, aligned, index = ENDPOINTS[name]
    wave = pulses(nonlinear.WRITE)
    mean_loads = nonlinear.loads

    def by_cycle(case, i, step, mesh):
        assert case == nonlinear.WRITE and i == index and step == 5
        q = mean_loads(case, i, step, mesh)
        col = list(mesh["labels"]).index("logic")
        assert np.allclose(q[:, col].reshape(5, -1), wave.mean(axis=0), rtol=1e-9, atol=1e-12)
        q[:, col] = wave.ravel()
        return q

    # The extracted grid and its independent 1.25 ps replay must see the same loads.
    with patch.object(nonlinear, "loads", by_cycle):
        split_supply.trial(
            name, nonlinear.WRITE, dc, io, upper=True, step=step_ps, aligned=aligned,
            rerun=report, index=index, minbreak=minbreak_ps, abstol_pa=10,
        )
    run_dir = nonlinear.W / "runs" / name
    args = read(run_dir / "params.json")
    _, mesh, _ = nonlinear.model(nonlinear.WRITE)
    q = np.load(run_dir / "load.npz")["values"]
    assert np.array_equal(q, by_cycle(nonlinear.WRITE, index, 5, mesh) * args["scale"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=ENDPOINTS)
    parser.add_argument("--report", action="store_true")
    a = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    run(a.name, a.report)
