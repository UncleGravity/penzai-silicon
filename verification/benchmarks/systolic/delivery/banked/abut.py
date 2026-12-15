# SPDX-License-Identifier: Apache-2.0
"""Sensitivity using long abutted capacitor rows, normalized to a single cell."""

from unittest.mock import patch

import fill
import numpy as np
import rails
from core import LAYOUT, ir, read


def setup(st, path, corner=None):
    point = {None: "FF/85/3.2", "slow": "SS/125/3.0", "fast": "FF/-40/3.6"}[corner]
    ac = {int(w): row for w, row in read(path / "fillers.json")[point].items()}
    cap = {int(w): ff * 1e-15 for w, ff in read(path / "static.json")[point].items()}

    def abutted(layout, mesh, replace, lossy):
        if lossy:
            return fill.fillers(layout, mesh, replace, ac)
        ports = {
            tuple(map(int, label.split("_")[1:])): i
            for i, label in enumerate(mesh["labels"])
            if label.startswith("zone_")
        }
        nx, ny = (max(a) + 1 for a in zip(*ports))
        src = layout / "chip_top.def"
        _, _, zones, old = fill._measured(src, ir.power_caps.ARCHIVE, nx, ny)
        small = fill.new_counts(src, nx, ny)
        delta = np.zeros_like(mesh["c"])
        for (x, y), i in ports.items():
            value = (
                small[x, y] * cap[4]
                if replace
                else sum(zones[x][y][f"fillcap_{w}"] * c for w, c in cap.items())
            )
            delta[i] = value - old[x][y] * 1e-9
        assert np.all(mesh["c"] + delta >= 0)
        return delta, []

    def update(m, trial, lossy=False):
        assert trial.fill in (0, 1)
        if trial.grid != 1:
            for g, h in (("gv", "hv"), ("gg", "hg")):
                m[g] /= trial.grid
                m[h][:, 1:] *= trial.grid
        delta, branches = abutted(LAYOUT, m, trial.fill, lossy)
        m["c"] += delta
        return branches

    st.enter_context(patch.object(rails, "change_mesh", update))


def compare(swapped):
    from core import OUT, write

    m = dict(np.load(OUT / rails.READ / "mesh.npz"))
    file = LAYOUT / "chip_top.def"
    nx, ny = 16, 12
    pc = ir.power_caps
    original = pc.estimate(file, nx, ny)
    actual = pc.estimate(swapped, nx, ny)
    assert actual["zone_logic_nf"] == original["zone_logic_nf"]
    assert actual["sram_nf"] == original["sram_nf"]
    counts = fill.new_counts(file, nx, ny)
    zones = pc._components(swapped, nx, ny)
    assert (
        sum(actual["fill_counts"].values())
        == actual["fill_counts"]["fillcap_4"]
        == int(counts.sum())
    )
    assert all(counts[x, y] == zones[x][y]["fillcap_4"] for x in range(nx) for y in range(ny))
    rails.change_mesh(m, rails.TRIALS["fill4"])
    ports = {
        tuple(map(int, n.split("_")[1:])): i
        for i, n in enumerate(m["labels"])
        if n.startswith("zone_")
    }
    for (x, y), i in ports.items():
        target = (actual["zone_fill_nf"][x][y] + actual["zone_logic_nf"][x][y]) * 1e-9
        np.testing.assert_allclose(m["c"][i], target, rtol=1e-12, atol=1e-24)
    summary = {
        "zones": len(ports),
        "original": {k: original[k] for k in ("def_sha256", "fill_counts", "fill_nf")},
        "small": {k: actual[k] for k in ("def_sha256", "fill_counts", "fill_nf")},
    }
    print(summary)
    write(OUT / "filler-proof.json", summary)


if __name__ == "__main__":
    import sys
    from pathlib import Path

    compare(Path(sys.argv[1]))
