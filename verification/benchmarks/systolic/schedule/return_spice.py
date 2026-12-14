# SPDX-License-Identifier: Apache-2.0
"""Recheck the readback minimum with the cycle-specific logic and live output pads."""

import argparse
import sys
from unittest.mock import patch

import numpy as np
import return_feedback
import return_paths
import return_window
from core import OUT, read
from cycle_power import pulses
from fp_stagger import moved

CASE = "q8-readback"


def run(shift, tight, review):
    out = OUT / f"readback{shift}{'-tight' if tight else ''}"
    dc = 3.437385 if tight else 3.42877
    if not review:
        (out / CASE).mkdir(parents=True)
        (out / "calibration").symlink_to(OUT / "calibration")
    wave = pulses(CASE)
    shift_load = moved(shift)

    def by_cycle(case, index, step, mesh):
        assert case == CASE and index == 0 and step == 5
        q = shift_load(case, index, step, mesh)
        col = list(mesh["labels"]).index("logic")
        np.testing.assert_allclose(
            q[:, col].reshape(5, -1), np.tile(wave.mean(0), (5, 1)), atol=1e-12, rtol=1e-9
        )
        q[:, col] = wave.ravel()
        return q

    argv = [
        "return_feedback",
        "low",
        "--case",
        CASE,
        "--step",
        "12",
        "--launch",
        "ff-data",
        "--index",
        "0",
        "--split",
        "--low",
    ]
    if review:
        argv.append("--review")
    with (
        patch.object(sys, "argv", argv),
        patch.object(return_feedback, "split_bias", lambda *_: (dc, 3.2835)),
        patch.object(return_feedback, "loads", by_cycle),
        patch.object(return_paths, "OUT", out),
        patch.object(return_window, "OUT", out),
        patch.object(return_feedback, "OUT", out),
    ):
        return_feedback.main()
    result = read(out / "return-q8-readback-ff-data-12-split-low-index0/review.json")
    assert result["io_screen"] and not result["rx_crossing_errors"]
    print(result["core"], result["sram"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("shift", type=int, choices=(0, -350))
    p.add_argument("--tight", action="store_true", help="Tighten core tolerance to ±0.25%%")
    p.add_argument("--review", action="store_true")
    a = p.parse_args()
    if not __debug__:
        p.error("Enable assertions")
    run(a.shift, a.tight, a.review)
