"""Read the closed-loop pad currents and independently reintegrate the extracted linear network."""

import argparse
from pathlib import Path

import numpy as np
from core import LAYOUT, MODELS, OUT, digest, read, write
from network import Network, inject, local
from readback import raw_read


def check(d, step):
    if not __debug__:
        raise ValueError("Analysis requires Python assertions")
    result = read(d / "feedback.json")
    for name, h in result["hashes"].items():
        assert digest(d / name) == h, name
    meta = read(d / "params.json")
    f = meta["feedback"]
    case = f["case"]
    assert result["case"] == case and result["profile"] == f["index"]
    assert meta["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert f["mesh_sha256"] == digest(OUT / case / "mesh.npz")
    assert f["current_sha256"] == digest(OUT / case / f"current-{f['index']}.npz")
    m = dict(np.load(OUT / case / "mesh.npz"))
    net = Network(m, step * 1e-12)
    net.package("center", forced=True)
    b = read(d / "bonds.json")
    saved = read(MODELS / "bonds.json")
    assert b["pins"][:27] == saved["pins"]
    assert np.allclose(np.array(b["center"]["L_nH"])[:27, :27], saved["center"]["L_nH"])
    assert np.allclose(
        np.array(b["center"]["R85_ohm"])[:16], saved["center"]["R85_ohm"][:16]
    )
    t, v = raw_read(d)
    n = int(t[-1] * 1000 // step) + 1
    # local() partitions its input into five equal parts. Omit at most four
    # terminal samples here. The primary ngspice check uses the full record.
    n -= n % 5
    active = inject(net, case, f["index"], step, m)
    src = active[:n]
    times = np.arange(n) * step * 0.001
    if f["pre_ns"] == 0:
        r = (times + f["anchor_ns"]) * 1000 / step
        ix = r.astype(int)
        w = (r - ix)[:, None]
        src = active[ix] * (1 - w) + active[ix + 1] * w
    del active

    def curve(name):
        return np.interp(times, t, v[name])

    # Impose the ten measured I/O rail currents. Solve for the six core
    # bond currents with the other fourteen signal bonds magnetically coupled.
    i = np.column_stack([curve(f"i(lbw{p})") for p in b["pins"]])
    k = [net.node("bond" + str(j)) for j in range(16)]
    src[:, k[:10]] += i[:, :10]
    mutual = np.array(b["center"]["L_nH"])[10:16, 16:] * 1e-9
    src[:, k[10:]] -= np.diff(i[:, 16:], axis=0, prepend=i[:1, 16:]) @ mutual.T / net.dt
    # Each pad-side current sensor shares its load equally across the rail.
    for idx, side in enumerate("vg"):
        a = idx * net.n
        src[:, a : a + 3] -= curve(f"i(vavg{side})")[:, None] / 3
    dc = result["source_V"]
    expected = np.column_stack(
        [
            curve(f"pg{side}{j}") - (dc if side == "v" else 0)
            for side in "vg"
            for j in range(3)
        ]
    )
    v.clear()
    state, r = net.integrate(src, dc_state=True)
    worst = abs(state[:, [0, 1, 2, net.n, net.n + 1, net.n + 2]] - expected).max()
    out = d / f"replay-{step:g}"
    out.mkdir(exist_ok=True)
    local(net, state, m, src, dc, out)
    a = np.load(out / "extrema.npz")
    mask = a["time_ns"] >= f["pre_ns"]
    mn = a["min_V"][mask].min()
    mx = a["max_V"][mask].max()
    stats = {
        "residual": r,
        "step_ps": step,
        "end_ns": times[-1],
        "full_trace_feed_mV": 1000 * worst,
        "min_V": mn,
        "max_V": mx,
        "min_difference_mV": 1000 * (mn - result["core"]["min_V"]),
        "max_difference_mV": 1000 * (mx - result["core"]["max_V"]),
    }
    print(d.name, stats, flush=True)
    write(out / "check.json", stats)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument(
        "--step",
        choices=(5, 2.5, 1.25),
        type=float,
        default=1.25,
        help="Replay step in ps",
    )
    args = ap.parse_args()
    for directory in args.runs:
        check(directory, args.step)
