# SPDX-License-Identifier: Apache-2.0
"""Vary only the eight data series resistors of a completed Q8 return replay."""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from core import BASE, LAYOUT, OUT, digest, read, write
from readback import raw_read

FIXED = ("deck.cir", "grid.inc", "forcing.npz", "grid-check.json", "bi_24t.spice", "in_s.spice")


def crossings(folder):
    from analyse import edges

    t, v = raw_read(folder)
    x = np.array([[edges(t, v[f"rx{i}"], level) for level in (0.8, 1.5, 2.0)] for i in range(8)])
    assert x.shape == (8, 3, 2)
    assert np.all((x[:, :, 0] > 80) & (x[:, :, 0] < 112))
    assert np.all((x[:, :, 1] > 120) & (x[:, :, 1] < 152))
    return x


def run(src, dst, text, endpoint, step):
    dst.parent.mkdir(parents=True)
    dst.mkdir()
    for name in ("drives", "models", "profiles", "captures", "q8-readback"):
        (dst.parent / name).symlink_to(OUT / name, target_is_directory=True)
    for lib in src.glob("*.ngspice"):
        (dst / lib.name).symlink_to(lib.resolve())
    for name in FIXED:
        shutil.copyfile(src / name, dst / name)
    (dst / "inputs.inc").write_text(text)
    meta = read(src / "params.json")
    meta["inputs_sha256"] = digest(dst / "inputs.inc")
    write(dst / "params.json", meta)
    with (dst / "log").open("w") as log:
        cmd = ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"]
        subprocess.run(cmd, cwd=dst, stdout=log, stderr=subprocess.STDOUT, check=True)
    verifier = Path(__file__).resolve().parents[1] / "dual/return_feedback.py"
    cmd = [sys.executable, verifier, endpoint, "--case", "q8-readback", "--step", str(step)]
    cmd += ["--launch", "ff-data", "--index", "0", "--split", "--review"]
    if endpoint == "low":
        cmd.append("--low")
    subprocess.run(cmd, env={**os.environ, "POWER_OUT": str(dst.parent)}, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("endpoint", choices=("high", "low"))
    p.add_argument("ohms", type=float, choices=(67.32, 68.0, 68.68))
    p.add_argument("target", type=Path, help="Fresh experiment directory")
    p.add_argument("--report", action="store_true", help="Only compare saved runs")
    a = p.parse_args()
    if not __debug__:
        p.error("Keep assertions enabled")
    step, low = (12, "-low") if a.endpoint == "low" else (10, "")
    src = OUT / f"return-q8-readback-ff-data-{step}-split{low}-index0"
    dst = a.target.resolve() / src.name
    text = (src / "inputs.inc").read_text()
    for bit in range(8):
        block = re.search(rf"(?ms)^\.subckt out{bit} .*?^\.ends out{bit}$", text)
        old = "Rseries r_in resistor_r 47.0"
        assert block and block[0].splitlines().count(old) == 1
        text = text.replace(block[0], block[0].replace(old, f"Rseries r_in resistor_r {a.ohms}"))
    rails = (3.4228, 3.2835) if low else (3.4572, 3.3165)
    for folder in (src, dst):
        if folder == dst:
            if not a.report:
                run(src, dst, text, a.endpoint, step)
            assert (dst / "inputs.inc").read_text() == text
            assert all(digest(src / f) == digest(dst / f) for f in FIXED)
        meta = read(folder / "params.json")
        result = read(folder / "review.json")
        assert result["case"] == "q8-readback" and result["launch"] == "ff-data"
        assert (result["upstream_V"], result["io_upstream_V"]) == rails
        assert result["index"] == 0 and result["step_ps"] == step
        assert result["dc"]["pass_dc"] and result["passes_current_check"]
        assert not result["rx_crossing_errors"]
        assert meta["deck_sha256"] == digest(folder / "deck.cir")
        assert meta["inputs_sha256"] == digest(folder / "inputs.inc")
        assert meta["trace_sha256"] == digest(BASE / "q8-readback/high-activity.vcd")
        assert result["def_sha256"] == digest(LAYOUT / "chip_top.def")
        assert result["raw_sha256"] == digest(folder / "signals.raw")
        print(
            folder,
            "receiver V",
            result["rx_min_V"],
            result["rx_max_V"],
            "longest below -0.3 V (ns)",
            max(result["rx_below_minus_0v3_ns"]),
            "core V",
            result["core"]["min_V"],
            result["core"]["max_V"],
        )
    delta = (crossings(dst) - crossings(src)) * 1000
    print(
        "Max added ps at 2 V rising and 0.8 V falling", delta[:, 2, 0].max(), delta[:, 0, 1].max()
    )


if __name__ == "__main__":
    main()
