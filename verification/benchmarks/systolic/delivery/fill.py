# SPDX-License-Identifier: Apache-2.0
"""Two-pole passive fill admittance for the Guard mesh, replacing static fill only."""

import json
import tarfile
from functools import lru_cache

import numpy as np

WIDTHS = (4, 8, 16)


def fit(f_Hz, c_ff, g_us):
    """Recover a passive two-pole C(s) from both parts of admittance."""
    s = 2j * np.pi * np.asarray(f_Hz) * 1e-9
    measured = c_ff + np.asarray(g_us) / s
    # Multiply C(s) by 1 + a*s + b*s² to recover a real polynomial.
    z = np.column_stack([np.ones_like(s), s, s * s, -s * measured, -s * s * measured])
    z = np.vstack([z.real, z.imag])
    d = np.linalg.norm(z, axis=0)
    n0, n1, n2, a, b = np.linalg.lstsq(z / d, np.r_[measured.real, measured.imag], rcond=None)[0] / d
    t1, t2 = sorted(np.roots([1, -a, b]))
    ci = n2 / b
    c1 = ((n1 - ci * a) - (n0 - ci) * t1) / (t2 - t1)
    c2 = n0 - ci - c1
    assert np.isreal(t1) and np.isreal(t2) and min(ci, c1, c2, t1, t2) > 0
    model = ci + c1 / (1 + s * t1) + c2 / (1 + s * t2)
    np.testing.assert_allclose(model.real, c_ff, rtol=1e-8, atol=0)
    np.testing.assert_allclose((model * s).real, g_us, rtol=1e-8, atol=0)
    return ci, c1, c2, t1 * 1e3, t2 * 1e3


@lru_cache(maxsize=2)
def _measured(path, archive, nx, ny):
    from core import ir

    pc = ir.power_caps
    with tarfile.open(archive) as stream:
        data = json.load(stream.extractfile("fill-cap.json"))
    assert (data["process"], data["temp_C"], data["supply_V"]) == ("FF", 85, 3.2)
    freq = data["frequencies_Hz"]
    static, default = {}, {}
    for width in WIDTHS:
        state = data["models"][f"fillcap_{width}"]["states"]["following"][""]
        default[width] = fit(freq, state["C_fF"], state["G_uS"])
        static[width] = state["C_fF"][freq.index(pc.FREQUENCY_HZ)] * 1e-15
    return static, default, pc._components(path, nx, ny), pc.estimate(path, nx, ny)["zone_fill_nf"]


@lru_cache
def new_counts(path, nx, ny):
    """Re-bin each replacement by left edge. Four placement sites occupy 2.24 µm."""
    from core import ir

    pc = ir.power_caps
    dx = (pc.CORE_X1 - pc.CORE_X0) / nx
    dy = (pc.CORE_Y1 - pc.CORE_Y0) / ny
    counts = np.zeros((nx, ny), dtype=int)
    with path.open() as stream:
        for line in stream:
            if line.startswith("UNITS DISTANCE MICRONS "):
                dbu = int(line.split()[3])
            if line.startswith("END COMPONENTS"):
                break
            if pc.STANDARD_CELL + "fillcap_" not in line:
                continue
            fields = line.split()
            width = int(fields[2].rsplit("_", 1)[1])
            assert width in (4, 8, 16) and fields[-2] in ("N", "FS", "S", "FN")
            pos = fields.index("(")
            x, y = map(int, fields[pos + 1 : pos + 3])
            iy = min(ny - 1, max(0, int((y / dbu - pc.CORE_Y0) / dy)))
            for i in range(width // 4):
                xx = (x + i * round(2.24 * dbu)) / dbu
                ix = min(nx - 1, max(0, int((xx - pc.CORE_X0) / dx)))
                counts[ix, iy] += 1
    return counts


def fillers(layout, mesh, replace, lossy):
    """Replace only original filler C. Each series branch has R=tau/C."""
    from core import ir

    ports = {
        tuple(map(int, label.split("_")[1:])): i
        for i, label in enumerate(mesh["labels"])
        if label.startswith("zone_")
    }
    nx, ny = (max(axis) + 1 for axis in zip(*ports))
    path = layout / "chip_top.def"
    static, default, zones, fill_nf = _measured(path, ir.power_caps.ARCHIVE, nx, ny)
    new = new_counts(path, nx, ny)
    counts = {w: np.zeros_like(mesh["c"]) for w in WIDTHS}
    n4 = np.zeros_like(mesh["c"])
    for (x, y), port in ports.items():
        for w in WIDTHS:
            counts[w][port] = zones[x][y][f"fillcap_{w}"]
        n4[port] = new[x, y]
    assert new.sum() == n4.sum() == sum(n.sum() * w // 4 for w, n in counts.items()) > 0
    old = sum(n * static[w] for w, n in counts.items())
    np.testing.assert_allclose(old.sum(), np.asarray(fill_nf).sum() * 1e-9, rtol=1e-12, atol=0)
    if replace:
        counts = {4: n4}
    if not lossy:
        # Keep the original nF summation order for byte-exact SPICE mesh signatures.
        archived = np.zeros_like(old)
        for xy, port in ports.items():
            archived[port] = fill_nf[xy[0]][xy[1]] * 1e-9
        np.testing.assert_allclose(archived, old, rtol=1e-12, atol=0)
        delta = sum(n * static[w] for w, n in counts.items()) - archived
        assert np.all(delta >= 0)
        return delta, []
    cinf = -old
    branches = []
    for width, n in counts.items():
        ci, a, b, t1, t2 = default[width] if lossy is True else lossy[width]
        cinf += n * ci * 1e-15
        branches.extend([(n * a * 1e-15, t1 * 1e-12), (n * b * 1e-15, t2 * 1e-12)])
    assert np.all(mesh["c"] + cinf >= 0)
    return cinf, branches
