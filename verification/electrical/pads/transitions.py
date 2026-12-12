"""Check driven output slew against the active A-to-PAD Liberty arc and PEX."""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package"))
from analyse import edges
from bundle import DEFAULT_PD, check, sha, verify

# Process, V, degrees C and representative external pF, excluding PAD capacitance.
CORNERS = {
    "ff_n40C_3v63": ("ff", 3.63, -40, 8.055),
    "tt_025C_3v30": ("typical", 3.30, 25, 12.2),
    "ss_125C_2v97": ("ss", 2.97, 125, 17.1),
}
# The shared bundle pins FF. Only this additional comparison reads TT and SS.
EXTRA_LIBS = {
    "tt_025C_3v30": "ef5ea44c1edb56ed10bc622a3d0436d3f2e6643b9636cf090151d63129aeee9c",
    "ss_125C_2v97": "e8084a0cedc9e537bcb3fcbd136d19e07cdc979c970b63c9fd91e6fb27a005ea",
}
CELL = "gf180mcu_ocd_io__bi_24t"


def liberty(path, slow, slew, load):
    data = (
        path.read_text()
        .split(f'cell ("{CELL}") {{')[1]
        .split('pin ("PAD") {')[1]
        .split("\n\t\tpin (")[0]
    )
    limit = float(re.search(r"max_transition : ([\d.]+);", data)[1])
    cin = float(re.search(r"\bcapacitance : ([\d.]+);", data)[1])
    select = 'when : "!IE&OE&' + ("SL" if slow else "!SL") + '";'
    (arc,) = [
        row
        for row in data.split("timing () {")[1:]
        if select in row and 'related_pin : "A";' in row
    ]
    out = {"limit_ns": limit}
    for key, table in re.findall(
        r'(cell_rise|cell_fall|rise_transition|fall_transition) \("del_1_3_6"\) \{([^}]+)',
        arc,
    ):
        a, b, v = [
            np.array(re.findall(r"-?\d+\.\d+", s), float) for s in table.split(";")[:3]
        ]
        if not (
            a[0] <= slew <= a[-1] and abs(b[0] - cin) < 1e-5 and cin + load <= b[-1]
        ):
            raise ValueError("No extrapolation beyond the characterized table")
        z = v.reshape(len(a), len(b))
        out[key] = np.interp(slew, a, [np.interp(load + cin, b, row) for row in z])
        if key == "rise_transition":
            out["unloaded_rise_min_ns"] = z[:, 0].min()
    if len(out) != 6:
        raise ValueError("Unexpected Liberty format")
    return out


def run(d, pdk, models, cfg, slow, slew, step):
    proc, v, temp, load = cfg
    d.mkdir(parents=True)
    for f in [models / "bi_24t.spice", *(pdk / "libs.tech/ngspice").glob("*.ngspice")]:
        (d / f.name).symlink_to(f.resolve())
    inc = "\n".join(
        f'.lib "sm141064.ngspice" {prefix}{proc}'
        for prefix in ["", "diode_", "res_", "moscap_", "mimcap_"]
    )
    dt = slew / 0.8
    deck = f"""Driven byte with permanent OE, no precharge or receiver clamps
.include "design.ngspice"
{inc}
.include "bi_24t.spice"
.temp {temp}
VDD vdd 0 {v}
XP a 0 vdd 0 0 vdd pad 0 0 {"vdd" if slow else "0"} vdd 0 y {CELL}
VA a 0 PWL(0 0 3n 0 {3 + dt}n {v} 23n {v} {23 + dt}n 0)
Cload pad 0 {load}p
.save v(a) v(pad)
.control
set numdgt=12
set wr_singlescale
tran {step}p 43n 0 {step}p
wrdata wave v(a) v(pad)
quit
.endc
.end
"""
    (d / "deck.cir").write_text(deck)
    with (d / "log").open("w") as f:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=d,
            stdout=f,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=120,
        )
    if "aborted" in (d / "log").read_text().lower():
        raise ValueError(f"Aborted {d}")
    t, x, y = np.loadtxt(d / "wave").T
    t = t * 1e9
    if (
        abs(t[-1] - 43) > 1e-5
        or np.any(np.diff(t) <= 0)
        or not np.isfinite([t, x, y]).all()
    ):
        raise ValueError(f"Invalid waveform {d}")
    out = {"deck_sha256": sha(d / "deck.cir"), "wave_sha256": sha(d / "wave")}
    for edge, idx, low, high in [
        ("rise", t < 23, 0.1, 0.9),
        ("fall", t >= 23, 0.9, 0.1),
    ]:
        (launch,) = edges(t[idx], x[idx], v / 2)
        (middle,) = edges(t[idx], y[idx], v / 2)
        start = edges(t[idx], y[idx], low * v)[0]
        end = edges(t[idx], y[idx], high * v)[-1]
        if not launch < middle or not start < middle < end:
            raise ValueError("Unexpected edge order")
        out["cell_" + edge] = middle - launch
        out[edge + "_transition"] = end - start
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--pdk", type=Path, default=DEFAULT_PD)
    p.add_argument("--slew", nargs="+", type=float, default=[0.08, 0.5, 1.0])
    p.add_argument("--step", type=float, default=10.0)
    a = p.parse_args()
    report = {
        "manifest_sha256": verify(a.models, a.pdk),
        "simulator_sha256": sha(Path(shutil.which("ngspice"))),
        "cases": [],
    }
    receipt = json.loads((a.models / "flat-pads.json").read_text())[CELL]
    if receipt["lvs"] != "unique" or receipt["pex"] != sha(a.models / "bi_24t.spice"):
        raise ValueError("Unverified pad")
    for name, cfg in CORNERS.items():
        lib = a.pdk / "libs.ref/gf180mcu_ocd_io/lib" / f"gf180mcu_ocd_io__{name}.lib"
        if name in EXTRA_LIBS:
            check(lib, EXTRA_LIBS[name])
        for slew in a.slew:
            for slow in (0, 1):
                arc = liberty(lib, slow, slew, cfg[-1])
                d = a.out / f"{name}-SL{slow}-{slew}"
                result = run(d, a.pdk, a.models, cfg, slow, slew, a.step)
                report["cases"].append(
                    {
                        "corner": name,
                        "lib_sha256": sha(lib),
                        "load_pf": cfg[-1],
                        "input_ns": slew,
                        "SL": slow,
                        "liberty_ns": arc,
                        "pex_ns": result,
                    }
                )
                print(
                    d.name,
                    *(
                        round(result[k], 3)
                        for k in (
                            "cell_rise",
                            "cell_fall",
                            "rise_transition",
                            "fall_transition",
                        )
                    ),
                    flush=True,
                )
    (a.out / "summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
