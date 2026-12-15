# SPDX-License-Identifier: Apache-2.0
"""Extract the filler layouts and check their AC response across 60 conditions."""

import itertools
import json
import math
import os
import shutil
import subprocess
import tarfile
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from core import OUT, PDK, ir
from fill import WIDTHS, fit

LIB = "gf180mcu_as_sc_mcu7t3v3"
PROC = {"FF": "ff", "TT": "typical", "SS": "ss"}
REF = ("FF", 85, 3.2)
SWEEP = list(itertools.product(PROC, (-40, 25, 85, 125), (3.0, 3.2, 3.3, 3.45, 3.6)))
# Frequencies in MHz, explicitly including all four archive points.
# fmt: off
MHZ = (1, 5, 10, 20, 25, 30, 40, 50, 75, 100, 120, 150, 175, 200, 250, 300, 400, 500,
       625, 750, 900, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 6000, 10000)
# fmt: on


def run(work, command, stdin=""):
    env = dict(os.environ, HOME=str(work), TMPDIR=str(work), OMP_NUM_THREADS="1")
    p = subprocess.run(
        command,
        cwd=work,
        env=env,
        text=True,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=90,
    )
    if p.returncode or "Error:" in p.stdout:
        raise RuntimeError(p.stdout)
    return p.stdout


def extract(work):
    for w in WIDTHS:
        shutil.copy(PDK / "libs.ref" / LIB / "mag" / f"{LIB}__fillcap_{w}.mag", work)
    run(
        work,
        ["magic", "-dnull", "-noconsole", "-rcfile", str(PDK / "libs.tech/magic/gf180mcuD.magicrc")],
        Path(__file__).with_name("extract.tcl").read_text(),
    )
    for w in WIDTHS:
        deck = (work / f"fillcap_{w}.spice").read_text()
        assert f".subckt {LIB}__fillcap_{w} VDD VNW VPW VSS" in deck and "C0 " in deck


def simulate(work, proc, temp, v):
    tech = PDK / "libs.tech/ngspice"
    lines = [
        "Three isolated PEX fillcap rail measurements",
        f'.include "{tech}/design.ngspice"',
        f'.lib "{tech}/sm141064.ngspice" {PROC[proc]}',
        f'.lib "{tech}/sm141064.ngspice" diode_{PROC[proc]}',
        ".options num_threads=1 klu reltol=1e-5 abstol=1e-13 vntol=1e-6",
        f".temp {temp}",
    ]
    for w in WIDTHS:
        lines += [
            f".include fillcap_{w}.spice",
            f"V{w} d{w} 0 dc {v} ac 1",
            f"X{w} d{w} d{w} 0 0 {LIB}__fillcap_{w}",
        ]
    lines += [".control", "set wr_singlescale", "set numdgt=16", "set appendwrite"]
    for f in MHZ:
        lines += [f"ac lin 1 {f}Meg {f}Meg", "wrdata ac.dat i(v4) i(v8) i(v16)"]
    (work / "test.sp").write_text("\n".join(lines + ["quit", ".endc", ".end", ""]))
    output = work / "ac.dat"
    output.unlink(missing_ok=True)
    run(work, ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "test.sp"])
    rows = output.read_text().splitlines()
    for mhz, row in zip(MHZ, rows, strict=True):
        f, *values = map(float, row.split())
        assert f == mhz * 1e6 and len(values) == 6
        for w, re, im in zip(WIDTHS, values[::2], values[1::2], strict=True):
            c, g = -im * 1e15 / (2 * math.pi * f), -re * 1e6
            assert c > 0 and g > 0
            yield (proc, temp, v, mhz, w), (c, g)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        extract(work)
        results = dict(row for p in SWEEP for row in simulate(work, *p))
    with tarfile.open(ir.power_caps.ARCHIVE) as t:
        archive = json.load(t.extractfile("fill-cap.json"))
    rows = defaultdict(dict)
    for p in SWEEP:
        for w in WIDTHS:
            c, g = zip(*(results[*p, m, w] for m in MHZ))
            params = fit([m * 1e6 for m in MHZ], c, g)
            rows["/".join(map(str, p))][w] = params
            if p == REF:
                model = archive["models"][f"fillcap_{w}"]["states"]["following"][""]
                np.testing.assert_allclose(
                    params, fit(archive["frequencies_Hz"], model["C_fF"], model["G_uS"]), rtol=1e-8
                )
    (OUT / "fillers.json").write_text(json.dumps(rows, indent=2) + "\n")
    for f in (25, 250, 1000, 3000):
        for w in (8, 16):
            ratio = [(w / 4) * results[*p, f, 4][0] / results[*p, f, w][0] for p in SWEEP]
            print(f, w, min(ratio), max(ratio))
