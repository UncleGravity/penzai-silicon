"""One-way return-current replay. Separate the measured pad loads from the old 70 mA lumped core."""

import argparse
from pathlib import Path

import numpy as np
from core import IO, LAYOUT, MODELS, OUT, digest, read, write
from network import Network, inject, local


def waveform(path):
    meta = read(path / "params.json")
    params = meta["params"]
    for name in ("pad.inc", "deck.cir"):
        assert digest(path / name) == next(
            h
            for p, h in meta["views"].items()
            if p == name or p.endswith("/" + path.name + "/" + name)
        )
    assert "aborted" not in (path / "log").read_text()
    deck = (path / "deck.cir").read_text()
    assert f"Icore vcore gcore {params['current']}" in deck
    assert f"Ccore vcore gcore {meta['core_nf']}n" in deck
    fn = path / "signals.raw"
    with fn.open("rb") as stream:
        header = []
        while True:
            line = stream.readline()
            if line == b"Binary:\n":
                break
            assert line
            header.append(line.decode().rstrip())
        offset = stream.tell()
    names = [line.split()[1] for line in header[header.index("Variables:") + 1 :]]
    rows = int(
        next(line for line in header if line.startswith("No. Points:")).split()[-1]
    )
    z = np.memmap(fn, offset=offset, dtype="<f8", mode="r").reshape(rows, len(names))
    bonds = read(MODELS / "bonds.json")
    if (path / "bonds.json").exists():
        assert digest(path / "bonds.json") == meta["views"]["bonds.json"]
        updated = read(path / "bonds.json")
        assert updated["pins"][:27] == bonds["pins"]
        L = np.array(updated["center"]["L_nH"])
        assert (
            np.allclose(L[:27, :27], bonds["center"]["L_nH"])
            and np.linalg.eigvalsh(L).min() > 0
        )
        assert meta["def_sha256"] == digest(LAYOUT / "chip_top.def")
        bonds = updated
    vec = ["time", "v(vcore)", "v(gcore)"] + [f"i(lbw{n})" for n in bonds["pins"]]
    assert all(x in names for x in vec)
    t, vc, gc, *i = z[:, [names.index(x) for x in vec]].T
    assert t[-1] * 1e9 >= params["stop"] - 0.001 and np.all(np.diff(t) > 0)
    assert np.isfinite([t, vc, gc, *i]).all()
    return t, vc, gc, np.column_stack(i), meta, bonds


def apply(net, src, waves, delay):
    t, v, g, ii, meta, b = waves
    x = np.arange(len(src)) * net.dt - delay * 1e-9
    u = np.interp(x, t, v) - np.interp(x, t, g)
    i = np.column_stack([np.interp(x, t, a) for a in ii.T])
    ix = [net.node(f"bond{j}") for j in range(16)]
    src[:, ix[:10]] += i[:, :10]
    # Induced voltage from the prescribed signal wires. All wire currents
    # use the finger-to-die convention, including both return polarities.
    mutual = np.array(b[meta["params"]["bond"]]["L_nH"])[10:16, 16:] * 1e-9
    src[:, ix[10:]] -= (
        np.diff(i[:, 16:], axis=0, prepend=i[:1, 16:]) @ mutual.T / net.dt
    )
    # Capacitor companion with the same backward difference as the solver.
    # Remove the old DC current and capacitor, retaining only pad currents.
    dc = meta["params"]["current"]
    k = meta["core_nf"] * 1e-9 * np.diff(u, prepend=u[0]) / net.dt + dc
    p = k - i[:, 10:13].sum(axis=1)
    n = -k - i[:, 13:16].sum(axis=1)
    count = min(3, net.n)
    src[:, :count] += p[:, None] / count
    src[:, net.n : net.n + count] += n[:, None] / count
    return u, i, p, n


def correlate(waves):
    meta = waves[4]
    dc = meta["params"]["dc"]
    mesh = {
        "gv": np.zeros((1, 1)),
        "gg": np.zeros((1, 1)),
        "c": np.array([meta["core_nf"] * 1e-9]),
    }
    net = Network(mesh, 5e-12)
    net.package(meta["params"]["bond"], forced=True)
    count = round(waves[0][-1] / net.dt) + 1
    src = np.zeros((count, len(net.names)))
    src[:, 0] = -meta["params"]["current"]
    src[:, 1] = -src[:, 0]
    u, i, p, n = apply(net, src, waves, 0)
    z, res = net.integrate(src, dc_state=True)
    err_u = np.max(abs(dc + z[:, 0] - z[:, 1] - u))
    cur = z[:, [net.node("bond" + str(j)) for j in range(10, 16)]]
    err_i = np.max(abs(cur - i[:, 10:16]))
    return {
        "max_abs_differential_error_mV": float(err_u * 1e3),
        "max_abs_core_wire_error_mA": float(err_i * 1e3),
        "core_pad_residual_mA": [float(max(abs(k)) * 1e3) for k in (p, n)],
        "matrix_residual": res,
    }


def replay(path, case, index, starts):
    waves = waveform(path)
    meta = waves[4]
    params = meta["params"]
    assert params["interval"] == 40 and params["cap"] == 47 and params["cl"] == 0.6
    m = dict(np.load(OUT / case / "mesh.npz"))
    net = Network(m, 5e-12)
    net.package(params["bond"], forced=True)
    dest = OUT / case / f"{path.name}-overlay-{index}"
    dest.mkdir(exist_ok=True, parents=True)
    results = {
        "calibration": correlate(waves),
        "runs": [],
        "raw_sha256": digest(path / "signals.raw"),
    }
    print(path.name, results["calibration"], flush=True)
    assert results["calibration"]["max_abs_differential_error_mV"] < 1.0
    for t in starts:
        d = dest / f"at-{t:g}"
        d.mkdir(exist_ok=True)
        src = inject(net, case, index, 5, m)
        # The timing anchor is the old byte launch at 4 ns or the new 10 ns
        # experiment reference. Routed and skewed data keep their relative offsets.
        apply(net, src, waves, t - (10 if len(waves[5]["pins"]) == 30 else 4))
        state, res = net.integrate(src, dc_state=True)
        result = local(net, state, m, src, params["dc"], d)
        result.update(edge_ns=t, matrix_residual=res)
        results["runs"].append(result)
        print("SSO stress", path.name, t, result["min_V"], result["max_V"], flush=True)
        write(dest / "summary.json", results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case")
    ap.add_argument("index", type=int)
    ap.add_argument("deck")
    ap.add_argument("times_ns", type=float, nargs="+")
    a = ap.parse_args()
    path = Path(a.deck)
    replay(
        path if path.is_dir() else IO / "package" / path, a.case, a.index, a.times_ns
    )
