"""Recover power-grid currents from a completed coupled transient for the EM checks."""

import argparse
import os
from pathlib import Path

import numpy as np
from core import LAYOUT, OUT, digest, read, write
from readback import raw_read
from write_grid import terminal_response


def recover(run, step_ps):
    # ngspice takes more samples at switching edges. Average over equal
    # durations, so that narrow current spikes have the correct weight.
    if not __debug__ or not all(
        os.getenv(k) for k in ("POWER_BUILD", "POWER_LAYOUT", "POWER_OUT")
    ):
        raise ValueError(
            "Set POWER_BUILD, POWER_LAYOUT and a dedicated POWER_OUT and enable assertions"
        )
    args, result = read(run / "params.json"), read(run / "result.json")
    assert args["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert result["raw_sha256"] == digest(run / "signals.raw")
    assert result["params_sha256"] == digest(run / "params.json")
    assert args["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert result["passes_current_check"] and result["bus_ok"] and result["io_ok"]
    check = read(run / "check.json")
    assert check["ready_ok"] and check["residual"] < 1e-7 and check["error_mV"] < 0.35
    if result["args"]["upstream"] != "ideal":
        assert read(run / "op.json")["pass_dc"]
    if args.get("preamble_ns", 0) or args.get("pre_ns", 0):
        raise ValueError(
            "Use a run without a preamble to screen exactly the scored burst"
        )
    case = OUT / args["window"]
    mesh = dict(np.load(case / "mesh.npz"))
    q = np.load(run / "load.npz")["values"]
    t, waves = raw_read(run)
    assert abs(t[-1] - 200) < 1e-4
    pins = read(run / "bonds.json")["pins"][10:16]
    levels, (kcl, error, e1, e2) = terminal_response(run, mesh, q, t, waves, pins)
    assert kcl < 1e-6 and error < 1.1e-5 and max(e1, e2) < 1e-7
    step = step_ps * 1e-3
    n = round(t[-1] / step)
    assert abs(n * step - t[-1]) < 1e-4
    stamps = (np.arange(n) + 0.5) * step
    currents = np.column_stack([np.interp(stamps, t, x) for x in levels.T])
    # Port 0 of each rail is the voltage reference. Recover its current
    # from the other two feeds and the equal and opposite internal loads.
    u = currents[:, 6:]
    pos, neg = currents[:, :3], currents[:, 3:6]
    pos[:, 0] = -u.sum(1) - pos[:, 1:].sum(1)
    neg[:, 0] = u.sum(1) - neg[:, 1:].sum(1)
    dest = case / f"em-{run.name}-{step_ps:g}ps"
    dest.mkdir(exist_ok=True)
    np.savez_compressed(
        dest / "injections.npz", internal_A=u, positive_A=pos, negative_A=neg
    )
    record = {
        "scope": "VDD and VSS ports of the distributed core mesh, excluding pad current",
        "raw_sha256": result["raw_sha256"],
        "duration_ns": t[-1],
        "step_ps": step_ps,
        "VDD_mA": (1000 * pos.mean(0)).tolist(),
        "VSS_mA": (-1000 * neg.mean(0)).tolist(),
    }
    write(dest / "summary.json", record)
    print(case.name, dest.name, record)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run", type=Path)
    ap.add_argument("--step-ps", type=float, choices=(2.5, 5), default=5)
    recover(**vars(ap.parse_args()))
