# SPDX-License-Identifier: Apache-2.0
"""Use measured FF/min register paths and nonlinear I/O with the routed grid."""

import argparse
import sys
from unittest.mock import patch

import network
import nonlinear
import numpy as np
import rails
import return_feedback
import return_paths
import supply
from core import LAYOUT, OUT, digest, read, write
from cycle_power import pulses
from readback import raw_read
from scan import paths


def run(fill, step, index, review):
    source = "read_seed_" + digest(LAYOUT / "chip_top.def")[:8]
    f = OUT / "calibration/runs" / source
    if not review and not f.exists():
        wd = nonlinear.calibration()
        nonlinear.prepare(wd, case=rails.WRITE, name=source, fixture="short-low")
    assert read(f / "params.json")["def_sha256"] == digest(LAYOUT / "chip_top.def")
    out = OUT / ("live-" + fill)
    out.mkdir(exist_ok=True)
    if not (out / "calibration").exists():
        (out / "calibration").symlink_to(OUT / "calibration")
    real = supply.inputs

    def changed(case):
        m, a, r = real(case)
        rails.change_mesh(m, rails.TRIALS[fill])
        return m, a, r

    def load(case, i, step, m):
        assert step == 5 and i == index and case == rails.READ
        q = network.loads(case, i, step, m)
        col = list(m["labels"]).index("logic")
        wave = pulses(case)
        np.testing.assert_allclose(
            q[:, col].reshape(5, -1),
            np.tile(wave.mean(0), (5, 1)),
            rtol=1e-9,
            atol=1e-12,
        )
        q[:, col] = wave.ravel()
        return q

    argv = [
        "return_feedback",
        source,
        "--case",
        rails.READ,
        "--step",
        str(step),
        "--launch",
        "ff-data",
        "--index",
        str(index),
        "--split",
        "--low",
    ]
    if review:
        argv.append("--review")
    with (
        patch.object(sys, "argv", argv),
        patch.object(return_paths, "paths", paths),
        patch.object(supply, "inputs", changed),
        patch.object(return_feedback, "OUT", out),
        patch.object(return_feedback, "split_bias", lambda *_: (3.41285, 3.2835)),
        patch.object(return_feedback, "loads", load),
    ):
        return_feedback.main()
    folder = out / f"return-q8-readback-ff-data-{step:g}-split-low-index{index}"
    r = read(folder / "review.json")
    assert r["io_screen"] and not r["rx_crossing_errors"] and r["passes_current_check"]
    _, energy = raw_read(folder)
    pair = np.array([energy[f"pgv{i}"] - energy[f"pgg{i}"] for i in range(3)])
    r["feed_V"] = [float(pair.min()), float(pair.max())]
    r["filler_trial"] = fill
    write(folder / "review.json", r)
    print(r["core"], r["sram"], r["rx_min_V"], r["rx_max_V"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fill", choices=["control", "fill4"])
    p.add_argument("--step", type=float, default=10)
    p.add_argument("--index", type=int, default=0)
    p.add_argument("--review", action="store_true")
    a = p.parse_args()
    run(a.fill, a.step, a.index, a.review)
