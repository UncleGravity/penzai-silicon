"""Join the calibrated Rev 3 LVC drivers and 33 routed paths to the active pads.

Each driver uses the pin package and typical 3.3 V KiCad IBIS output of its
LVC245A (data) or LVC541A (clock). The archived paths model the series
resistor, PCB, socket and CoB up to the bond fingers. The caller stamps the
16 supply bonds. Here we add all self and mutual terms involving signals.

For routed launch, flight.json gives the data-minus-falling-clock correction
from the AMD unloaded pin reference to the TI input, plus the TI output to
pad delay relative to the 500 ohm / 50 pF fixture. D17–19 use the damped
300 mm polling ribbon. Equal buffer fixture delays and fixed driver rails
are assumptions. The manifest records the source studies and calibration.
"""

import argparse
import os
import re
import tarfile
import tempfile
from functools import partial
from pathlib import Path

import numpy as np
from core import LAYOUT, MODELS, OUT, ROOT, digest, read

BASE = Path(
    os.getenv("WRITE_DRIVES", ROOT / "build/verification/write-feedback-rev3/drives")
)


MANIFEST = "79e29013cc563a0bd7747a06e2b72a9d0b04f3f854fb7dd4e4dd90a64269c732"
ARCHIVE = "d0b5f7f3bef495a633e0150a14adf80e1c30a9d8b1658dbfe7858319f2a86a53"


def verify(base=BASE):
    """Bind the portable inputs to these board files, extracted layout and pad models."""
    manifest = base / "manifest.json"
    if not manifest.is_file() or digest(manifest) != MANIFEST:
        raise ValueError(
            f"Missing or changed {manifest}. Restore the pinned write-drives.tar.gz."
        )
    info = read(manifest)
    for key, root in (
        ("boards", ROOT),
        ("layout", LAYOUT),
        ("models", MODELS),
        ("files", base),
    ):
        for name, expected in info[key].items():
            p = root / name
            if not p.is_file() or digest(p) != expected:
                raise ValueError(f"Missing or changed write input {p}")
    launch = read(base / "launch.json")
    for name in ("launch.json", "fine-launch.json"):
        p = OUT / name
        if p.exists():
            data = read(p)
            if data.get("inputs", data) != launch:
                raise ValueError(
                    f"FPGA launch differs from the calibrated bridge in {p}"
                )
    return MANIFEST


def restore(path):
    """Restore into an absent directory only. Never replace an existing experiment."""
    if digest(path) != ARCHIVE:
        raise ValueError(f"Wrong write-drive archive {path}")
    if BASE.exists():
        return verify()
    BASE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BASE.parent) as work:
        staged = Path(work) / "drives"
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                if not member.isfile():
                    raise ValueError(member.name)
                archive.extract(member, staged, filter="data")
        verify(staged)
        staged.rename(BASE)
    return MANIFEST


def waveform(m, commands, clock):
    """Repeat charge-averaged IBIS coefficients on one shared, global 25 ps grid."""
    # Each KU/KD template holds its initial value, then 541 samples per
    # edge from -0.5 to +13 ns, with commands at 5 ns and 28 ns.
    raw = np.array(re.findall(r"\+ (\S+)n (\S+)", m[2]), float)
    t = [0.0]
    y = [raw[0, 1]]
    for command, edge in commands:
        k = int((edge == "fall") if clock else (edge == "rise"))
        w = raw[1 + 541 * k : 1 + 541 * (k + 1)]
        assert len(w) == 541 and abs(w[0, 0] - (4.5 + 23 * k)) < 1e-9
        t.extend(w[:, 0] - 5 - 23 * k + command)
        y.extend(w[:, 1])
    t = np.array(t)
    assert np.all(np.diff(t) > 0)
    ticks = np.arange(int(np.ceil(t[-1] * 40)) + 1)
    v = np.interp(ticks / 40, t, y)
    # Discard collinear points, including all constant stretches.
    keep = np.r_[True, abs(np.diff(v, 2)) > 1e-11, True]
    return (
        m[1]
        + "".join(f"\n+ {i / 40:.3f}n {z:.9g}" for i, z in zip(ticks[keep], v[keep]))
        + ")"
    )


def build(shift, start_ns, cycles=5, matched=True, profile="center", extra_ns=0):
    """Return SPICE lines, wire matrix and per-bit records. Shift is data minus clock fall."""
    if not __debug__:
        raise ValueError("Run without Python -O to check pad and bond mapping.")
    verify()
    channels = read(BASE / "channels.json")
    flight = read(BASE / "flight.json")
    b = read(BASE / "bonds.json")
    b["returns"] = [r["return_finger"] for r in channels]
    offsets = np.broadcast_to(shift, (32,))
    assert len(b["pins"]) == 49 and len(channels) == 33
    L = np.array(b[profile]["L_nH"])
    R = b[profile]["R85_ohm"]
    lines = []
    for j, row in enumerate(channels):
        i = 16 + j
        s = row["site"]
        assert b["pins"][i] == s
        clock = j == 32
        tim = read(BASE / f"cal{j}/report.json")
        edges = []
        for cycle in range(cycles):
            t = start_ns + 40 * cycle
            if clock:
                edges.extend([(t, "rise"), (t + 23, "fall")])
            else:
                edge = "rise" if cycle % 2 else "fall"
                delta = 0 if matched else flight[j][edge]
                edges.append((t + 23 + offsets[j] + delta + extra_ns, edge))
        commands = [(t - tim["pad"][e], e) for t, e in edges]
        row.update(pad_targets_ns=edges, driver_commands_ns=commands, calibration=tim)
        driver = (BASE / f"cal{j}/driver.inc").read_text()
        driver, n = re.subn(
            r"(?m)^(V(?:ku|kd) .+?PWL\()([^)]+)\)",
            partial(waveform, commands=commands, clock=clock),
            driver,
        )
        assert n == 2
        route = (BASE / f"route{j}.inc").read_text()
        g = row["return_finger"]
        assert route.count(f" cobU102_{g} ") == 1
        route = route.replace(f" cobU102_{g} ", f" cg{s} ")
        lines.extend(
            [
                *driver.splitlines(),
                f"Xdrv{s} 0 src{s} wdriver{s}",
                *route.splitlines(),
                f"Vcg{s} cobU102_{g} cg{s} 0",
                f".save i(Vcg{s})",
                f"Rbw{s} finger{s} bw{s} {R[i]}",
                f"Lbw{s} bw{s} p{s} {L[i, i]}n",
                f"Cbond{s} p{s} vn{s} 0.1p",
            ]
        )
        for k, other in enumerate(b["pins"][:i]):
            lines.append(
                f"Kbw{s}_{k} Lbw{s} Lbw{other} {L[i, k] / np.sqrt(L[i, i] * L[k, k]):.15g}"
            )
    assert sum(l.startswith("Kbw") for l in lines) == 1056
    return lines, b, channels


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", type=Path, help="Pinned write-drives.tar.gz")
    args = parser.parse_args()
    print("Checked 33 write paths", restore(args.restore) if args.restore else verify())
