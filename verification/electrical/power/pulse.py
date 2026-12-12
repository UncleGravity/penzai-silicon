"""Check the nonlinear package with a measured-activity lumped core load."""

import argparse
import shutil
import subprocess
from pathlib import Path

import numpy as np
from core import BASE, LAYOUT, OUT, PDK, ROOT, digest, ir, read, write
from readback import prove, stimulus


def compress(t, y):
    """Keep the PWL breakpoints required for a 50 µA maximum error."""
    keep = [0, len(y) - 1]
    pairs = [(0, len(y) - 1)]
    while pairs:
        i, j = pairs.pop()
        if j <= i + 1:
            continue
        q = slice(i + 1, j)
        error = abs(y[q] - (y[i] + (y[j] - y[i]) * (t[q] - t[i]) / (t[j] - t[i])))
        n = int(error.argmax())
        if error[n] > 5e-5:
            k = i + 1 + n
            keep.append(k)
            pairs.extend([(i, k), (k, j)])
    keep.sort()
    approx = np.interp(t, t[keep], y[keep])
    assert np.max(abs(y - approx)) < 5.01e-5
    assert abs(np.trapezoid(approx, t) / np.trapezoid(y, t) - 1) < 0.001
    return keep


def main(case, path, index):
    from analyse import report  # readback imports the package analysis module

    capture = BASE / case
    proof = prove(capture)
    assert proof["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    for p, h in read(OUT / case / "inputs.json").items():
        assert digest(ROOT / p) == h, p
    _, base = stimulus(path)
    assert base["options"]["d31_high"] == case.endswith("-high")
    meta = read(path / "params.json")
    assert meta["simulator_sha256"] == digest(Path(shutil.which("ngspice")))
    assert meta["params"]["current"] == 0.07 and meta["params"]["stop"] == 61
    _, leaf = ir.power_edges._arrivals((capture / "busy-edges.log").read_text())
    delay = 90 - leaf - base["inputs"]["1"]["pad_mid_ns"][0]
    load = OUT / case / f"current-{index}.npz"
    amps = np.load(load)["values"].sum(axis=1)
    times = np.arange(12201) * 0.005
    current = np.interp(times + delay, np.arange(len(amps)) * 0.005, amps)
    pts = compress(times, current)
    dest = OUT / case / f"{path.name}-pulse-{index}"
    dest.mkdir()
    for name in ("fets.json", "caps.json", "bonds.json", "pad.inc"):
        if (path / name).exists():
            shutil.copyfile(path / name, dest / name)
    for p in (PDK / "libs.tech/ngspice").glob("*.ngspice"):
        assert digest(p) == digest(path / p.name)
        (dest / p.name).symlink_to(p.resolve())
    deck = (path / "deck.cir").read_text()
    old = "Icore vcore gcore 0.07\n"
    assert deck.count(old) == 1
    pwl = (
        "Icore vcore gcore PWL("
        + "".join(f"\n+ {times[i]:.3f}n {current[i]:.12g}" for i in pts)
        + ")\n"
    )
    (dest / "deck.cir").write_text(deck.replace(old, pwl))
    meta["params"]["current"] = "PWL"
    meta["pulse"] = {
        "proof": proof,
        "index": index,
        "sha256": digest(load),
        "reference": digest(path / "summary.json"),
        "anchor_ns": delay,
        "min_A": float(current.min()),
        "max_A": float(current.max()),
        "mean_A": float(np.trapezoid(current, times) / times[-1]),
        "breakpoints": len(pts),
        "placed_nf": float(np.load(OUT / case / "mesh.npz")["c"].sum() * 1e9),
    }
    meta["deck_sha256"] = meta["views"]["deck.cir"] = digest(dest / "deck.cir")
    write(dest / "params.json", meta)
    with (dest / "log").open("w") as log:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=dest,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    result = report(dest)
    print("Lumped pulse", meta["pulse"])
    assert result["logic"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("deck", type=Path)
    p.add_argument(
        "--case", choices=["q8-readback", "q8-readback-high"], default="q8-readback"
    )
    p.add_argument("--index", type=int, choices=range(4), default=0)
    a = p.parse_args()
    main(a.case, a.deck, a.index)
