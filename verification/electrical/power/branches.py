"""Targeted EM screening of the core power-grid resistor branches.

GF180MCU Design Manual 14.2 tables 14.3 and 14.4. Use the stricter
unidirectional limit on mean |I| over the entire replay. RMS is only a
candidate-selection bound. Exclude virtual terminal-to-grid connections.
"""

import argparse
import re

import numpy as np
from core import BASE, LAYOUT, OUT, PDK, mesh, power_activity, read, write

MINIMUM = np.array([0, 0.23, 0.28, 0.28, 0.28, 0.44])
SHEET = np.array([0, 0.09, 0.09, 0.09, 0.09, 0.06])


def parse_network(case, rail, grid):
    (tech,) = (PDK / "libs.ref/gf180mcu_as_sc_mcu7t3v3/techlef").glob("*nom*.tlef")
    text = tech.read_text()
    for i in range(1, 6):
        body = text.split(f"LAYER Metal{i}\n", 1)[1].split(f"END Metal{i}")[0]
        assert float(re.search(r"RESISTANCE RPERSQ (\S+)", body)[1]) == SHEET[i]
        assert float(re.search(r"MINWIDTH (\S+)", body)[1]) == MINIMUM[i]
    assert len(re.findall(r"(?m)^\s*RESISTANCE 4\.5 ;", text)) == 4
    nodes = {}
    rows = []
    skipped = 0
    for line in (BASE / case / f"{rail}-grid.spice").open():
        if not line.startswith("R"):
            continue
        tag, a, b, r = line.split()
        u = nodes.setdefault(a, len(nodes))
        v = nodes.setdefault(b, len(nodes))
        if not (a.startswith("Node_") and b.startswith("Node_")):
            skipped += 1
            continue
        rows.append((u, v, float(r[2:]), int(tag[1:])))
    assert len(nodes) == grid.n
    u, v, r, ident = np.array(rows).T
    del nodes, rows
    u, v, ident = u.astype(int), v.astype(int), ident.astype(int)
    coords = grid.xy
    layers = np.array([int(s[-1]) if s else 0 for s in grid.lay])
    assert np.all(layers[v] - layers[u] >= 0) and np.all(layers[v] - layers[u] <= 1)
    via = layers[u] != layers[v]
    code = layers[u] + via * 5
    dx, dy = np.abs(coords[u] - coords[v]).T
    # Effective line width on long centerline segments. Off-center stubs
    # and amalgamated overlap nodes need separate layout inspection.
    inferred = (dx + dy) * SHEET[layers[u]] / r
    minimum = MINIMUM[layers[u]]
    width = np.maximum(minimum, inferred)
    # Take no M1 width credit beyond the minimum. Diagonal graph stubs
    # often represent a finger joining a wider rail.
    width[layers[u] == 1] = MINIMUM[1]
    # Where the entire horizontal graph edge lies on an explicit DEF
    # FOLLOWPIN, the drawn supply rail itself establishes a width floor.
    section = (
        (LAYOUT / "chip_top.def")
        .read_text()
        .split("SPECIALNETS ", 1)[1]
        .split("END SPECIALNETS")[0]
    )
    section = section.split("    - " + rail + " ", 1)[1].split("\n    - ", 1)[0]
    rows = {}
    for w, x, y, x1, y1 in re.findall(
        r"Metal1 (\d+) \+ SHAPE FOLLOWPIN \( (\d+) (\d+) \) \( (\d+) (\d+) \)", section
    ):
        assert y == y1 and int(w) >= 460
        rows.setdefault(int(y), []).append((int(x), int(x1), int(w) / 2000))
    assert rows
    db = np.rint(coords * 2000).astype(int)
    for h in np.flatnonzero((code == 1) & (dy == 0)):
        x, y = db[u[h]]
        x1 = db[v[h], 0]
        for a, b, w in rows.get(y, ()):
            if a <= min(x, x1) and max(x, x1) <= b:
                width[h] = w
                break
    cuts = np.rint(4.5 / r)
    assert np.allclose(4.5 / r[via], cuts[via], rtol=1e-5)
    units = np.where(via, cuts, width)
    lim = units * np.where(via, 0.58, np.where(code == 5, 4.5, 2.09))
    lim125 = units * np.where(via, 0.18, np.where(code == 5, 1.5, 0.67))
    # Inferred values above these widths indicate merged connectivity.
    unusual = ((dx > 0) & (dy > 0) | (inferred < minimum - 1e-4) | (width > 60)) & ~via
    return u, v, r * 1.28, ident, code, lim, lim125, units, unusual, skipped


def scan(case, rail, variants):
    report = read(BASE / case / "transient-ir-report.json")
    tree = power_activity.measure_clocks(BASE / case / "busy.vcd")
    grid = mesh(case, report, tree, rail)
    u, v, r, ident, kind, lim, lim125, units, irregular, skip = parse_network(
        case, rail, grid
    )
    print(case, rail, len(u), "grid edges", skip, "virtual terminals", flush=True)
    # Port 0 is Dirichlet. Rank every interconnect segment by the RMS of
    # its reconstructed waveform. RMS bounds either directional average.
    tr = np.empty((grid.P - 1, len(u)))
    for j in range(1, grid.P):
        z = grid.lu_ref.solve(grid.B[:, j].toarray().ravel())
        tr[j - 1] = (z[u] - z[v]) / r
    assert np.isfinite(tr).all()
    for variant in variants:
        dest = OUT / case / variant
        data = np.load(dest / "injections.npz")
        a = data["internal_A"]
        feed = data["positive_A" if rail == "VDD" else "negative_A"]
        if rail == "VSS":
            a = -a
        assert np.max(np.abs(a.sum(axis=1) + feed.sum(axis=1))) < 1e-7
        stim = np.column_stack([feed[:, 1:], a]) * 1000
        n = len(stim)
        cov = stim.T @ stim / n
        rms = np.zeros(len(u))
        for j in range(0, len(u), 16384):
            sl = slice(j, j + 16384)
            w = tr[:, sl]
            rms[sl] = np.sqrt(np.maximum(0.0, np.sum(w * (cov @ w), axis=0)))
        assert np.isfinite(rms).all()
        ratio = rms / lim
        results = {}
        for code in range(1, 10):
            edge_ids = np.flatnonzero(kind == code)
            ids = edge_ids[np.argsort(-ratio[edge_ids])]
            best = 0.0
            records = []
            # Stop only when RMS excludes every remaining branch from the lead.
            for j in range(0, len(ids), 128):
                if ratio[ids[j]] < best:
                    break
                sub = ids[j : j + 128]
                wave = stim @ tr[:, sub]
                avg = np.abs(wave).mean(axis=0)
                assert np.allclose(np.sqrt((wave**2).mean(axis=0)), rms[sub], atol=1e-7)
                best = max(best, (avg / lim[sub]).max())
                for k, h in enumerate(sub):
                    w = wave[:, k]
                    records.append(
                        {
                            "branch": f"R{ident[h]}",
                            "a": grid.xy[u[h]].tolist(),
                            "b": grid.xy[v[h]].tolist(),
                            "resistance_ohm": r[h] / 1.28,
                            "width_um_or_cuts": units[h],
                            "irregular": bool(irregular[h]),
                            "mean_abs_mA": avg[k],
                            "mean_mA": float(w.mean()),
                            "rms_mA": rms[h],
                            "peak_abs_mA": float(abs(w).max()),
                            "limit85_mA": lim[h],
                            "limit125_mA": lim125[h],
                            "fraction85": avg[k] / lim[h],
                            "fraction125": avg[k] / lim125[h],
                        }
                    )
            records.sort(key=lambda x: -x["fraction85"])
            name = f"M{code}" if code <= 5 else f"Via{code - 5}"
            untested = ratio[ids[len(records)]] if len(records) < len(ids) else 0.0
            assert untested <= best
            results[name] = {
                "count": len(ids),
                "irregular": int(irregular[ids].sum()),
                "exact": len(records),
                "omitted_rms_upper_fraction": untested,
                "upper_rms_fraction": ratio[ids[0]],
                "top": records[:8],
            }
            item = records[0]
            print(
                variant,
                rail,
                name,
                item["branch"],
                round(item["fraction85"], 3),
                round(item["mean_abs_mA"], 4),
                "width/cuts",
                round(item["width_um_or_cuts"], 3),
                item["a"],
                item["b"],
                flush=True,
            )
        write(
            dest / (rail + "-em.json"),
            {"rail": rail, "excluded_terminal_edges": skip, "groups": results},
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case")
    ap.add_argument("variants", nargs="+")
    ap.add_argument(
        "--rails", nargs="+", choices=["VDD", "VSS"], default=["VDD", "VSS"]
    )
    a = ap.parse_args()
    for rail in a.rails:
        scan(a.case, rail, a.variants)
