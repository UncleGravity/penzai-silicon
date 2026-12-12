"""Sample the READY load using the fitted 10 kΩ pulldown and the PEX driver."""

import re
import shutil
import subprocess

import numpy as np
from core import MODELS, PDK, WORK, digest, write
from models import DRIVES, verify_models


def ready():
    verify_models()
    package = MODELS
    dest = WORK / "pads/ready"
    dest.mkdir(parents=True, exist_ok=True)
    trace = (DRIVES / "ready.cir").read_text()
    ramp = re.search(r"4n 0 ([\d.]+)n 3.63 24n 3.63 ([\d.]+)n", trace)
    dc = 3.294495
    body = (package / "deck.cir").read_text()
    sub = body.split(".subckt out8 ")[1].split(".ends out8")[0]
    assert "Rbias post_n2 0 10k" in sub
    snip = body.splitlines()[:9]
    for f in (PDK / "libs.tech/ngspice").iterdir():
        if f.is_file() and not (dest / f.name).exists():
            (dest / f.name).symlink_to(f.resolve())
    shutil.copyfile(package / "pad.inc", dest / "pad.inc")
    snip += [
        f"Vio vio 0 {dc}",
        "Vg vg 0 0",
        f"Vcore vcore 0 {dc}",
        "Vgc gcore 0 0",
        f"Vin a gcore PWL(0 0 4n 0 {ramp[1]}n {dc} 24n {dc} {ramp[2]}n 0 43n 0)",
        "XP a gcore vio vg gcore vcore pad gcore gcore gcore vcore gcore y gf180mcu_ocd_io__bi_24t",
    ]
    for line in body.splitlines():
        if line.startswith(("Rbw53 ", "Lbw53 ")):
            snip.append(line.replace("pad8 ", "pad ").replace("land8 ", "land "))
    snip += [
        "Vcg cg 0 0",
        "Cbond " + sub.split("Cbond ", 1)[1],
        ".options itl4=100 reltol=1e-4 abstol=1e-12 vntol=1e-6 method=gear maxord=2",
        ".control",
        "set wr_singlescale",
        "set numdgt=12",
        "tran 5p 43n 0 5p",
        "wrdata currents.dat v(a) v(rx) i(vio) i(vg) i(vcore) i(vgc) i(lbw53)",
        "quit",
        ".endc",
        ".end",
    ]
    (dest / "deck.cir").write_text("\n".join(snip) + "\n")
    with (dest / "log").open("w") as log:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=dest,
            check=True,
        )
    data = np.loadtxt(dest / "currents.dat")
    t, _drive, rx = data.T[:3]
    assert (
        np.isfinite(data).all()
        and t[-1] >= 42.999e-9
        and "aborted" not in (dest / "log").read_text()
    )
    assert np.allclose(np.interp([1e-9, 18e-9, 40e-9], t, rx), [0, dc, 0], atol=0.1)
    for rise, at in [("rise", 4.0), ("fall", 24.0)]:
        ix = (t >= (at - 3) * 1e-9) & (t <= (at + 16) * 1e-9)
        wave = data[ix, 3:].copy()
        # Bond polarity is from outside towards the die. The controlled
        # internal input source uses gcore and is intentionally ideal.
        wave[:, 4] *= -1
        np.savez(dest / f"{rise}.npz", time=t[ix] - at * 1e-9, injection=wave)
    write(
        dest / "summary.json",
        {
            "rx_min": float(rx.min()),
            "rx_max": float(rx.max()),
            "deck_sha256": digest(dest / "deck.cir"),
            "risetime_ns": float(ramp[1]) - 4,
            "falltime_ns": float(ramp[2]) - 24,
            "peak_abs_mA": (np.abs(data[:, 3:]).max(axis=0) * 1e3).tolist(),
        },
    )


if __name__ == "__main__":
    ready()
