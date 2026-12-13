# SPDX-License-Identifier: Apache-2.0
"""Integrate the accumulator flip-flop's isolated VDD rail for four bit transitions."""

import argparse
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def measure(root, here):
    exe = "ngspice"
    lib = "gf180mcu_as_sc_mcu7t3v3"
    cell = lib + "__dfxtp_2"
    spice = (root / "libs.ref" / lib / "spice" / (lib + ".spice")).read_text()
    ff = re.search(r"(?ms)^\.subckt " + cell + r" .*?^\.ends[^\n]*", spice)[0]
    assert ff.splitlines()[0].split()[2:] == [
        "VDD",
        "VNW",
        "VPW",
        "VSS",
        "CLK",
        "D",
        "Q",
    ]
    print(
        "load_fF step_ps stable0 rise stable1 fall (fJ excluding external C*V^2 on rise)",
        flush=True,
    )
    for load, step in ((0, 5), (0, 2), (5, 5), (20, 5)):
        name = f"ff_{load}f_{step}ps"
        deck = here / (name + ".cir")
        log = here / (name + ".log")
        cap = f"Cout q 0 {load}f" if load else ""
        meas = "\n".join(
            f".meas tran q{i} INTEG i(vdd) from={i * 40}n to={40 + i * 40}n\n.meas tran v{i} FIND v(q) AT={37 + i * 40}n"
            for i in (1, 2, 3, 4)
        )
        deck.write_text(f"""Shohin dfxtp_2 TT 3.3 V cell-only energy
.include "design.ngspice"
.lib "sm141064.ngspice" typical
.temp 25
.options reltol=1e-5 abstol=1e-13 vntol=1e-7
{ff}
Vdd vdd 0 3.3
Vclk clk 0 pulse(0 3.3 9.925n 150p 150p 22.85n 40n)
Vd d 0 pulse(0 3.3 84.925n 150p 150p 79.85n 320n)
Xff vdd vdd 0 0 clk d q {cell}
{cap}
.tran {step}p 201n 0 {step}p
{meas}
.end
""")
        subprocess.run(
            [exe, "-n", "-b", "-o", str(log), str(deck)],
            cwd=root / "libs.tech/ngspice",
            stdout=subprocess.DEVNULL,
            check=True,
        )
        vals = dict(re.findall(r"(?m)^([qv][1-4])\s*=\s*([-0-9.e+]+)", log.read_text()))
        for i, expected in enumerate((0, 3.3, 3.3, 0), 1):
            assert abs(float(vals[f"v{i}"]) - expected) < 0.01
        energy = [-float(vals[f"q{i}"]) * 3.3e15 for i in (1, 2, 3, 4)]
        energy[1] -= load * 3.3**2
        print(load, step, *(round(x, 4) for x in energy), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pdk", type=Path, default=Path("artifacts/pdk-18519922/gf180mcuD")
    )
    with TemporaryDirectory() as here:
        measure(parser.parse_args().pdk.resolve(), Path(here))
