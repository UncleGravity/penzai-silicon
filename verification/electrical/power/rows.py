"""Independent M1 check integrating KCL along each drawn horizontal standard-cell rail.

A PDNSim branch can run diagonally between two nodes on the *same* cell
terminal. The sum across a vertical cut of the full drawn row is independent
of these internal graph shortcuts. Device-level current crowding is excluded.
"""

import argparse
import itertools
import re
from collections import defaultdict

import numpy as np
from branches import parse_network
from core import BASE, LAYOUT, OUT, mesh, power_activity, read, write


def strokes(rail):
    section = (
        (LAYOUT / "chip_top.def")
        .read_text()
        .split("SPECIALNETS ", 1)[1]
        .split("END SPECIALNETS")[0]
    )
    section = section.split("    - " + rail + " ", 1)[1].split("\n    - ", 1)[0]
    rows = defaultdict(list)
    for w, x, y, x1, y1 in re.findall(
        r"Metal1 (\d+) \+ SHAPE FOLLOWPIN \( (\d+) (\d+) \) \( (\d+) (\d+) \)", section
    ):
        assert y == y1 and int(w) == 1200
        rows[int(y)].append((int(x), int(x1)))
    assert len(rows) > 100
    return rows


def integrate(case, rail):
    rows = strokes(rail)
    report = read(BASE / case / "transient-ir-report.json")
    tree = power_activity.measure_clocks(BASE / case / "busy.vcd")
    grid = mesh(case, report, tree, rail)
    u, v, r, _ident, kind, *_ = parse_network(case, rail, grid)
    via = kind == 6
    u, v, r = u[via], v[via], r[via]
    assert all(grid.lay[k] == "Metal1" for k in u)
    cells = np.unique(grid.B[:, 19:].indices)
    assert all(grid.lay[k] == "Metal1" for k in cells)
    taps = grid.B[cells, 1:].toarray()
    # The actual drop is coupled to the Metal2 strap. Assign the cut there,
    # even if the nearest graph node on M1 is offset due to node merging.
    xy = np.rint(
        np.vstack([grid.xy[cells], np.c_[grid.xy[v, 0], grid.xy[u, 1]]]) * 2000
    ).astype(int)
    y0 = min(rows)
    (dy,) = set(np.diff(sorted(rows)))
    y = (np.rint((xy[:, 1] - y0) / dy) * dy + y0).astype(int)
    assert np.max(abs(y - xy[:, 1])) < dy * 0.5
    keys = []
    for yi, (x, _) in zip(y, xy):
        parts = [(a, b) for a, b in rows[yi] if a - 1200 <= x <= b + 1200]
        if len(parts) != 1:
            raise ValueError(f"Unmapped tap {x} {yi}: {rows[yi]}")
        keys.append((yi, parts[0][0], x))
    m = np.zeros((len(xy), grid.P - 1))
    m[: len(cells)] = taps
    for j in range(1, grid.P):
        z = grid.lu_ref.solve(grid.B[:, j].toarray().ravel())
        m[len(cells) :, j - 1] = (z[v] - z[u]) / r
    keys = np.array(keys)
    points, which = np.unique(keys, axis=0, return_inverse=True)
    q = np.zeros((len(points), grid.P - 1))
    np.add.at(q, which, m)
    ix = np.r_[
        0,
        1 + np.flatnonzero(np.any(np.diff(points[:, :2], axis=0), axis=1)),
        len(points),
    ]
    for a, b in itertools.pairwise(ix):
        q[a:b] = np.cumsum(q[a:b], axis=0)
    print(
        case,
        rail,
        "rows",
        len(ix) - 1,
        "points",
        len(points),
        "terminals",
        len(cells),
        "via groups",
        len(u),
        "max row imbalance basis",
        np.max(abs(q[ix[1:] - 1])),
        flush=True,
    )
    return points, ix, q, taps, grid.xy[cells], len(u)


def scan(case, rail, variants):
    points, ix, q, taps, cell_xy, nvia = integrate(case, rail)
    ends = ix[1:] - 1
    for variant in variants:
        dest = OUT / case / variant
        data = np.load(dest / "injections.npz")
        a = data["internal_A"]
        feed = data["positive_A" if rail == "VDD" else "negative_A"]
        if rail == "VSS":
            a = -a
        stim = np.column_stack([feed[:, 1:], a]) * 1000
        cov = stim.T @ stim / len(stim)

        def worst(weights, cov=cov, stim=stim):
            rms = np.sqrt(np.maximum(0.0, np.sum(weights * (weights @ cov), axis=1)))
            order = np.argsort(-rms)
            best = 0.0
            for j in range(0, len(weights), 128):
                if rms[order[j]] < best:
                    break
                ids = order[j : j + 128]
                waves = stim @ weights[ids].T
                mean = np.abs(waves).mean(axis=0)
                k = mean.argmax()
                if mean[k] > best:
                    idx = ids[k]
                    best = mean[k]
                    peak = float(np.abs(waves[:, k]).max())
                    signed = float(waves[:, k].mean())
            return int(idx), {
                "mean_abs_mA": float(best),
                "mean_mA": signed,
                "rms_mA": float(rms[idx]),
                "peak_abs_mA": peak,
            }

        imbalance = float(np.max(abs(stim @ q[ends].T)))
        k, rail_stats = worst(q)
        j, cell_stats = worst(taps)
        result = {
            "scope": __doc__,
            "rail": rail,
            "n_rows": len(ends),
            "n_cuts": len(q) - len(ends),
            "n_cell_taps": len(taps),
            "n_via1_groups": nvia,
            "max_row_kcl_mA": imbalance,
            "cut": rail_stats,
            "cell": cell_stats,
        }
        rail_stats.update(
            fraction85=rail_stats["mean_abs_mA"] / (2.09 * 0.6),
            width_um=0.6,
            y_um=points[k, 0] / 2000,
            left_um=points[k, 2] / 2000,
            right_um=points[k + 1, 2] / 2000,
        )
        cell_stats.update(
            one_finger_fraction85=cell_stats["mean_abs_mA"] / (2.09 * 0.23),
            xy=cell_xy[j].tolist(),
        )
        print(
            variant,
            rail,
            "KCL mA",
            imbalance,
            "row",
            rail_stats,
            "cell",
            cell_stats,
            flush=True,
        )
        write(dest / (rail + "-rows.json"), result)
        assert imbalance < 1e-4


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case")
    ap.add_argument("variants", nargs="+")
    a = ap.parse_args()
    for rail in ("VDD", "VSS"):
        scan(a.case, rail, a.variants)
