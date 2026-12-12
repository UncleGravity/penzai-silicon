"""Measure rail currents of physical receiving pads including the routed load and finite drive."""

import argparse
import shutil
import subprocess

import numpy as np
from core import MODELS, PDK, WORK, digest, read, write
from models import DRIVES, verify_models


def characterize(cell, site, edge, dc=3.294495):
    src = DRIVES / f"{cell}-{edge}.cir"
    dest = WORK / ("pads-high" if dc == 3.442 else "pads") / f"{cell}-{edge}"
    dest.mkdir(parents=True, exist_ok=True)
    deck = src.read_text()
    pex = MODELS / f"{cell}.spice"
    inv = read(MODELS / "flat-pads.json")["gf180mcu_ocd_io__" + cell]
    assert digest(pex) == inv["pex"] and inv["lvs"] == "unique"
    for f in (PDK / "libs.tech/ngspice").iterdir():
        if f.is_file() and not (dest / f.name).exists():
            (dest / f.name).symlink_to(f.resolve())
    shutil.copyfile(pex, dest / "pad.inc")
    # Shift the previous pad stimulus to its source midpoint, keeping the post-edge ringing.
    a = deck.index("Vdrive drive 0 PWL(")
    b = deck.index("Vboard board 0", a)
    source = np.fromstring(
        deck[a:b].split("PWL(")[1].replace("+ ", "").split(")")[0], sep=" "
    ).reshape(-1, 2)
    tv, w = source.T
    w -= float(deck[b:].splitlines()[0].split()[-1])
    (k,) = np.where(np.diff(w >= 1.65))[0]
    anchor = tv[k] + (1.65 - w[k]) * (tv[k + 1] - tv[k]) / (w[k + 1] - w[k])
    tv = tv - anchor + 3e-9
    t0 = np.unique(np.r_[0, tv[(tv > 0) & (tv < 11e-9)], 11e-9])
    header = deck.splitlines()[:7] + [
        '.include "pad.inc"',
        ".temp -40",
        f"Vvio vio 0 {dc}",
        "Vvg vg 0 0",
        f"Vcore core 0 {dc}",
        "Vgcore gcore 0 0",
    ]
    header += [
        "Vdrive drive 0 PWL("
        + "".join(f"\n+ {t:.14g} {v:.14g}" for t, v in zip(t0, np.interp(t0, tv, w)))
        + ")"
    ]
    header += [
        "Vboard board 0 0",
        "Rdriver drive input 78",
        "Vpin input pad 0",
        "Rpull input board 10k",
    ]
    for line in deck.splitlines():
        if line.startswith(("Xpad ", "Cload ")):
            header.append(" ".join("gcore" if x == "0" else x for x in line.split()))
    header += [
        ".option method=gear maxord=2 itl4=100 reltol=1e-4 abstol=1e-12 vntol=1e-6",
        ".control",
        "set wr_singlescale",
        "set numdgt=12",
        "tran 2.5p 11n 0 2.5p",
        "wrdata currents.dat v(pad) v(y) i(vvio) i(vvg) i(vcore) i(vgcore) i(vpin)",
        "quit",
        ".endc",
        ".end",
    ]
    (dest / "deck.cir").write_text("\n".join(header) + "\n")
    with (dest / "log").open("w") as log:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=dest,
            check=True,
        )
    data = np.loadtxt(dest / "currents.dat")
    t, p, y = data.T[:3]
    assert (
        np.isfinite(data).all()
        and t[-1] > 10.999e-9
        and "aborted" not in (dest / "log").read_text()
    )
    assert abs(y[-1] - y[0]) > 3 and (y[-1] > y[0]) == (edge == "rise")
    (j,) = np.where(np.diff(p >= 1.65))[0]
    ref = t[j] + (1.65 - p[j]) * (t[j + 1] - t[j]) / (p[j + 1] - p[j])
    x = data[:, 3:].copy()
    x[:, -1] *= -1  # signed injections at DVDD, DVSS, VDD, VSS and PAD, into the board
    err = abs(x.sum(axis=1)).max()
    assert err < 1e-5, err
    np.savez(dest / "currents.npz", time=t - ref, injection=x)
    record = {
        "cell": cell,
        "site": site,
        "edge": edge,
        "dc_V": dc,
        "kcl_A": err,
        "load_pf": float(deck.split("Cload y 0 ")[1].split("p")[0]),
        "pC": (np.trapezoid(x, t, axis=0) * 1e12).tolist(),
        "min_mA": (x.min(axis=0) * 1000).tolist(),
        "max_mA": (x.max(axis=0) * 1000).tolist(),
        "source_sha256": digest(src),
        "pex_sha256": digest(pex),
    }
    write(dest / "summary.json", record)
    print(cell, edge, err, record["pC"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upper", action="store_true")
    a = p.parse_args()
    verify_models()
    for cell, site in [("in_s", 1), ("bi_24t", 44)]:
        for edge in ("rise", "fall"):
            characterize(cell, site, edge, 3.442 if a.upper else 3.294495)
