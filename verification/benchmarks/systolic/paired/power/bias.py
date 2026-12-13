"""Central-difference current response for a powered GF180 receive pad at each rail."""

import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from core import WORK, digest

STEP = 0.080


def pulse(folder, idx, delta, tref):
    template = (folder / "deck.cir").read_text()
    pin = ("Vvio", "Vvg", "Vcore", "Vgcore")[idx]

    def perturb(m):
        return m[1] + str(float(m[2]) + delta)

    body, n = re.subn(rf"(?m)^({pin} \S+ 0 )([\d.]+)$", perturb, template)
    assert n == 1
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        d = Path(tmp)
        for f in list(folder.glob("*.ngspice")) + [folder / "pad.inc"]:
            (d / f.name).symlink_to(f)
        (d / "deck.cir").write_text(body)
        log = subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=d,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=True,
        )
        assert b"aborted" not in log.stdout.lower()
        values = np.loadtxt(d / "currents.dat")
    assert values[-1, 0] > 10.99e-9 and abs(values[-1, 2] - values[0, 2]) > 2.9
    currents = np.array([np.interp(tref, values[:, 0], v) for v in values[:, 3:].T]).T
    currents[:, -1] *= -1
    assert abs(currents.sum(axis=1)).max() < 1e-6
    return currents


def characterize(kinds):
    for kind in kinds:
        for edge in ("rise", "fall"):
            d = WORK / "pads" / f"{kind}-{edge}"
            tref = np.loadtxt(d / "currents.dat")[:, 0]
            data = dict(np.load(d / "currents.npz"))
            assert len(tref) == len(data["time"])
            gradients = np.stack(
                [(pulse(d, i, STEP, tref) - pulse(d, i, -STEP, tref)) / (2 * STEP) for i in range(4)], axis=2
            )
            assert np.isfinite(gradients).all()
            np.savez(d / "sensitivities.npz", dIdV=gradients, step=STEP, deck=digest(d / "deck.cir"))
            print(kind, edge, abs(gradients).max(), flush=True)


if __name__ == "__main__":
    import sys

    characterize(sys.argv[1:] or ("bi_24t", "in_s"))
