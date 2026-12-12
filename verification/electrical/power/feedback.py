"""Run a 30-wire Q8 package deck with the extracted six-feed core grid in ngspice."""

import argparse
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from core import BASE, LAYOUT, OUT, PDK, ROOT, digest, ir, read, write
from network import loads
from readback import SOLVERS, prove, stimulus


def shift(deck, delay):
    """Hold initial I/O levels during recorded core prehistory."""

    def move(m):
        def later(n):
            old = float(n[1])
            return f"{old + delay:.14g}n" if old else n[0]

        return re.sub(r"(?<![\w.])([0-9.]+)n\b", later, m[0])

    result, n = re.subn(r"(?m)^V(?:shape|ku|kd) [^\n]+ PWL\([^)]*\)", move, deck)
    assert n == 10
    return result


def feed(lines, side, g):
    # Port reduction preserves passivity of the whole matrix, not the sign
    # of each off-diagonal entry. Stamp every signed branch, once.
    n = len(g)
    assert np.max(abs(g - g.T)) < 1e-7 and np.max(abs(g.sum(1))) < 1e-7
    g = (g + g.T) * 0.5
    assert np.linalg.eigvalsh(g)[0] > -1e-8
    for i in range(n):
        a = f"pg{side}{i}"
        lines.append(f".save v({a})")
        for j in range(i):
            b = f"pg{side}{j}"
            lines.append(f"Gpg{side}{i}_{j} {a} {b} {a} {b} {-g[i, j]:.16g}")
    # Reciprocal coupling to the common pad rail. A third of the pad load
    # returns through each feed and the pads see the mean of those feeds.
    for j in range(3):
        prev = "0" if j == 0 else f"avg{side}{j - 1}"
        lines.append(
            f"Eavg{side}{j} avg{side}{j} {prev} pg{side}{j} 0 0.3333333333333333"
        )
        lines.append(f"Favg{side}{j} pg{side}{j} 0 Vavg{side} 0.3333333333333333")
    lines.append(f"Vavg{side} avg{side}2 {side}core 0")
    lines.append(f".save i(Vavg{side})")


def reduce_pwl(t, y):
    eps = min(2e-5, abs(y).max() * 0.0002)
    while True:
        keep = {0, len(y) - 1}
        stack = [(0, len(y) - 1)]
        while stack:
            a, b = stack.pop()
            if a + 1 == b:
                continue
            x = slice(a + 1, b)
            error = abs(y[x] - y[a] - (y[b] - y[a]) * (t[x] - t[a]) / (t[b] - t[a]))
            k = error.argmax()
            if error[k] > eps:
                mid = a + 1 + k
                keep.add(mid)
                stack.extend([(a, mid), (mid, b)])
        idx = sorted(keep)
        fit = np.interp(t, t[idx], y[idx])
        if abs(np.trapezoid(y - fit, t)) < 0.0004 * np.trapezoid(abs(y), t):
            return idx, fit
        eps *= 0.5


def make_grid(m, t, q):
    lines = ["* Reduced VDD and VSS and placed differential capacitance"]
    for side in "vg":
        feed(lines, side, m["g" + side])
    delta = np.zeros_like(t)
    for j, c in enumerate(m["c"]):
        if c:
            lines.append(f"Cpg{j} pgv{j} pgg{j} {c:.16g}")
        y = q[:, j]
        if np.any(y):
            k, fit = reduce_pwl(t, y)
            delta += fit - y
            lines.append(f"Ipg{j} pgv{j} pgg{j} PWL(")
            lines.extend(f"+ {x:.14g}n {z:.14g}" for x, z in zip(t[k], y[k]))
            lines[-1] += ")"
    print("aggregate peak current error, A", abs(delta).max(), flush=True)
    assert abs(delta).max() < 1e-4
    return "\n".join(lines) + "\n"


def prepare(src, dest, index, step, cold, sparse=False, minbreak=0.75):
    if not __debug__ or not 0 < step <= 12:
        raise ValueError("Use Python assertions and a maximum step in (0, 12] ps")
    meta = read(src / "params.json")
    case = "q8-readback" + ("-high" if meta["options"]["d31_high"] else "")
    proof = prove(BASE / case)
    assert proof["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    for p, h in read(OUT / case / "inputs.json").items():
        assert digest(ROOT / p) == h, p
    _, analog = stimulus(src)
    solver = digest(Path(shutil.which("ngspice")))
    assert solver == meta["simulator_sha256"] and SOLVERS[solver] == "stock-47"
    p = meta["params"]
    assert p["current"] == 0.07 and p["stop"] == 61
    _, leaf = ir.power_edges._arrivals((BASE / case / "busy-edges.log").read_text())
    anchor = 90 - leaf - analog["inputs"]["1"]["pad_mid_ns"][0]
    delay = 0.0 if cold else anchor
    stop = 61 + delay
    grid = OUT / case / "mesh.npz"
    m = dict(np.load(grid))
    amps = loads(case, index, 5, m)
    offsets = np.arange(len(amps)) * 0.005 - (anchor - delay)
    k = (offsets > 0) & (offsets < stop)
    t = np.r_[0.0, offsets[k], stop]
    q = np.vstack(
        (
            [np.interp(0, offsets, y) for y in amps.T],
            amps[k],
            [np.interp(stop, offsets, y) for y in amps.T],
        )
    )
    assert not np.any(q[:, :3]) and offsets[-1] > stop
    deck = (src / "deck.cir").read_text()
    pins = read(src / "bonds.json")["pins"][10:16]
    assert pins == list(ir.bond_geometry.PINS)
    for i, pin in enumerate(pins):
        side = "vg"[i // 3]
        old = f"Lbw{pin} bw{pin} {side}core "
        assert deck.count(old) == 1
        deck = deck.replace(old, f"Lbw{pin} bw{pin} pg{side}{i % 3} ")
    if not sparse:
        assert deck.count(".options itl1=") == 1
        deck = deck.replace(".options itl1=", ".options klu itl1=")
    if delay:
        deck = shift(deck, delay)
    for key, repl in [
        ("Ccore vcore gcore", ".include grid.inc"),
        ("Icore vcore gcore", ""),
        ("tran ", f"tran {step}p {stop:.14g}n 0 {step}p"),
    ]:
        deck, n = re.subn("^" + key + ".*$", repl, deck, flags=re.MULTILINE)
        assert n == 1
    if minbreak:
        # Leave PWL data unchanged. Use the deck analysis task so the minimum
        # separation for solver breakpoints is applied by stock ngspice.
        assert 0 < minbreak <= 1
        tran = re.search(r"(?m)^tran .+$", deck)[0]
        deck = deck.replace(tran, "run").replace(
            ".control\n", f".options minbreak={minbreak}p\n.{tran}\n.control\n"
        )
    dest.mkdir(parents=True)
    for file in ["pad.inc", "fets.json", "caps.json", "bonds.json"]:
        shutil.copyfile(src / file, dest / file)
    for file in (PDK / "libs.tech/ngspice").glob("*.ngspice"):
        assert digest(file) == digest(src / file.name)
        (dest / file.name).symlink_to(file.resolve())
    (dest / "deck.cir").write_text(deck)
    (dest / "grid.inc").write_text(make_grid(m, t, q))
    meta["deck_sha256"] = meta["views"]["deck.cir"] = digest(dest / "deck.cir")
    meta["views"]["grid.inc"] = digest(dest / "grid.inc")
    meta["feedback"] = {
        "proof": proof,
        "case": case,
        "index": index,
        "anchor_ns": anchor,
        "pre_ns": delay,
        "step_ps": step,
        "minbreak_ps": minbreak,
        "mesh_sha256": digest(grid),
        "current_sha256": digest(OUT / case / f"current-{index}.npz"),
        "reference_sha256": digest(src / "summary.json"),
        "cap_nF": m["c"].sum() * 1e9,
    }
    meta["options"]["step"] = step
    meta["core_nf"] = meta["feedback"]["cap_nF"]
    p.update(stop=stop, current="distributed")
    write(dest / "params.json", meta)
    print(dest, case, anchor, step, flush=True)


def run(dest):
    with (dest / "log").open("x") as f:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=dest,
            stdout=f,
            stderr=subprocess.STDOUT,
            check=True,
        )
    if "aborted" in (dest / "log").read_text().lower():
        raise RuntimeError(f"Incomplete transient, see {dest / 'log'}")


def terminals(m, v, pins):
    """Recover signed currents from G*V at the native adaptive solver points."""
    parts = []
    residuals = {}
    for side, feeds in zip("vg", (pins[:3], pins[3:]), strict=True):
        volts = np.column_stack([v[f"pg{side}{j}"] for j in range(len(m["c"]))])
        # Subtract common mode before multiplying by the nearly singular grid.
        current = (volts - volts[:, 0:1]) @ m["g" + side].T
        bounds = np.column_stack([v[f"i(lbw{i})"] for i in feeds])
        pad = v[f"i(vavg{side})"]
        e = volts[:, :3].mean(1) - v[side + "core"]
        kcl = current[:, :3] + pad[:, None] / 3 - bounds
        residuals[side + "_mean_error_V"] = float(np.max(abs(e)))
        residuals[side + "_feed_error_A"] = float(np.max(abs(kcl)))
        assert abs(e).max() < 1e-7 and abs(kcl).max() < 1e-6
        parts.append(np.column_stack([volts[:, 0], current[:, 1:]]))
    # The internal load at each port must flow back into its paired return.
    diff = parts[0][:, 3:] + parts[1][:, 3:]
    residuals["pair_error_A"] = float(abs(diff).max())
    residuals["samples_above_1uA"] = int((abs(diff).max(axis=1) >= 1e-6).sum())
    # Bound the voltage change from forcing either rail's modeled currents
    # onto its paired rail. Keep the original current screen independent.
    residuals["pair_correction_bound_V"] = float(
        max((abs(diff) @ np.max(abs(m[h][:, 3:]), axis=0)).max() for h in ("hv", "hg"))
    )
    return parts, residuals


def summarize(dest, recover=terminals):
    from analyse import read as signals
    from analyse import report
    from readback import range_ns

    if not __debug__:
        raise ValueError("Analysis requires Python assertions")
    meta = read(dest / "params.json")
    f = meta["feedback"]
    case = f["case"]
    assert f["proof"] == prove(BASE / case)
    assert meta["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert f["proof"]["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert f["mesh_sha256"] == digest(OUT / case / "mesh.npz")
    assert f["current_sha256"] == digest(OUT / case / f"current-{f['index']}.npz")
    assert SOLVERS[meta["simulator_sha256"]] == "stock-47"
    package = report(dest)
    m = dict(np.load(OUT / case / "mesh.npz"))
    pins = read(dest / "bonds.json")["pins"][10:16]
    assert pins == list(ir.bond_geometry.PINS)
    t, waves = signals(dest)
    (pos, neg), res = recover(m, waves, pins)
    log = (dest / "log").read_text()
    (linear_solver,) = re.findall(r"Using (.+) as Direct Linear Solver", log)
    # Keep native time points. Interpolate just the boundary at the bus start.
    start = f["pre_ns"]
    first = t.searchsorted(start, side="right")

    def crop(x):
        return np.vstack(([np.interp(start, t, y) for y in x.T], x[first:]))

    p, n = crop(pos), crop(neg)
    times = np.r_[0.0, t[first:] - start]
    assert abs(times[-1] - 61.0) < 0.0001 and np.all(np.diff(times) > 0)
    del waves, pos, neg
    # The two response matrices already pair each VDD tap with its local VSS.
    # Column zero is the reference voltage. Other columns are injections.
    edges = np.r_[0, np.cumsum(m["sizes"])]
    assert len(edges) == 17 and m["hv"].shape == m["hg"].shape
    lo = np.empty((len(times), 17))
    hi = np.empty_like(lo)
    where = {}
    for j in range(0, len(times), 192):
        sl = slice(j, j + 192)
        u = p[sl] @ m["hv"].T - n[sl] @ m["hg"].T
        lo[sl] = np.minimum.reduceat(u, edges, axis=1)
        hi[sl] = np.maximum.reduceat(u, edges, axis=1)
        for name, fn, op in [("min", np.argmin, min), ("max", np.argmax, max)]:
            a, b = np.unravel_index(fn(u), u.shape)
            value = u[a, b]
            if name not in where or op(where[name]["V"], value) == value:
                where[name] = {
                    "V": value,
                    "time_ns": times[j + a],
                    "xy_um": m["xy"][b].tolist(),
                    "probe": int(b),
                    "VDD": float(p[j + a] @ m["hv"][b]),
                    "VSS": float(n[j + a] @ m["hg"][b]),
                }
    assert np.isfinite(lo).all() and np.isfinite(hi).all()
    np.savez_compressed(dest / "extrema.npz", time_ns=times, min_V=lo, max_V=hi)
    result = {
        "case": case,
        "profile": f["index"],
        "step_ps": f["step_ps"],
        "prior_ns": f["pre_ns"],
        "minbreak_ps": f.get("minbreak_ps", 0.0),
        "passes_current_check": bool(
            res["pair_error_A"] < 1e-6
            if "pair_error_A" in res
            else res["modal_feed_KCL_A"] < 1e-6
        ),
        "linear_solver": linear_solver,
        "source_V": meta["params"]["dc"],
        "logic": range_ns(times, lo[:, 16], hi[:, 16]),
        "sram": range_ns(times, lo[:, :16].min(axis=1), hi[:, :16].max(axis=1)),
        "core": range_ns(times, lo.min(axis=1), hi.max(axis=1)),
        "where": where,
        "probes": len(m["hv"]),
        "points": len(times),
        "residuals": res,
        "io_V": package["ring_V"],
        "mean_feeds_V": package["core_V"],
        "bus_logic": package["logic"],
        "clock_anchor_error_ps": package["anchor_error_ps"],
        "solver": package["solver"],
        "hashes": {
            k: digest(dest / k)
            for k in (
                "params.json",
                "deck.cir",
                "grid.inc",
                "signals.raw",
                "summary.json",
                "extrema.npz",
            )
        },
    }
    result["passes_voltage_screen"] = bool(
        lo.min() >= 3
        and hi.max() <= 3.6
        and package["ring_V"][0] >= 3
        and package["ring_V"][1] <= 3.63
    )
    write(dest / "feedback.json", result)
    print(result["core"], res, flush=True)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("deck", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--index", type=int, choices=range(4), default=0)
    ap.add_argument("--step", type=float, default=12)
    ap.add_argument("--cold", action="store_true")
    ap.add_argument(
        "--sparse", action="store_true", help="Use stock SPARSE instead of KLU"
    )
    ap.add_argument(
        "--minbreak",
        type=float,
        default=0.75,
        help="Minimum spacing of solver breakpoints in ps (0 uses ngspice default)",
    )
    args = ap.parse_args()
    prepare(
        args.deck,
        args.dest,
        args.index,
        args.step,
        args.cold,
        args.sparse,
        args.minbreak,
    )
    run(args.dest)
    result = summarize(args.dest)
    if not result["passes_current_check"]:
        raise RuntimeError(
            "Internal current residual >= 1 microampere. Results are diagnostic."
        )
    if not result["bus_logic"] or not result["passes_voltage_screen"]:
        raise RuntimeError("Completed readback failed logic or voltage checks")
