"""Replay the measured I/O currents through the original core grid and six bonds."""

import argparse
from pathlib import Path

import numpy as np
from core import MODELS, OUT, digest, read, write
from network import Network, loads, local
from readback import raw_read
from write_grid import signature


def envelope_error(dest, out):
    """Compare local VDD minus VSS across the entire trace, including both edges."""
    with (
        np.load(dest / "extrema.npz") as native,
        np.load(out / "extrema.npz") as replay,
    ):
        target = replay["time_ns"]
        t = native["time_ns"]
        assert t[0] <= target[0] and target[-1] <= t[-1]
        return float(
            1000
            * max(
                abs(np.interp(target, t, a) - b).max()
                for key in ("min_V", "max_V")
                for a, b in zip(native[key].T, replay[key].T, strict=True)
            )
        )


def check(dest, step=1.25):
    if not __debug__:
        raise ValueError("Analysis requires Python assertions")
    result = read(dest / "feedback.json")
    meta = read(dest / "params.json")
    for files in (meta.get("files", {}), result.get("hashes", {})):
        for name, h in files.items():
            assert digest(dest / name) == h, name
    grid = read(dest / "grid-check.json")
    mesh = dict(np.load(OUT / "q8-step/mesh.npz"))
    q = loads("q8-step", meta["index"], 5, mesh) * meta["scale"]
    pre = meta["pre_ns"]
    before = round(pre * 200)
    assert 0 <= before <= len(q) and abs(before - pre * 200) < 1e-6
    if before:
        q = np.vstack([q[-before:], q])
    assert grid["inputs_sha256"] == signature(mesh, q)
    assert digest(dest / "grid.inc") == grid["grid_sha256"]
    net = Network(mesh, step * 1e-12)
    profile = meta.get("profile", "center")
    assert profile in ("center", "high")
    net.package(profile, forced=True)
    b = read(dest / "bonds.json")
    pins = b["pins"]
    ref = read(MODELS / "bonds.json")
    assert len(set(pins)) == len(pins) == 49 and pins[:16] == ref["pins"][:16]
    for key in ("L_nH", "R85_ohm"):
        ours, old = (np.array(j[profile][key]) for j in (b, ref))
        sl = (slice(16),) * len(old.shape)
        np.testing.assert_allclose(ours[sl], old[sl], atol=1e-8, rtol=1e-6)
    t, v = raw_read(dest)
    assert abs(t[-1] - len(q) * 0.005) < 1e-4
    refine = round(5 / step)
    assert step * refine == 5
    n = len(q) * refine
    times = np.arange(n) * step * 0.001
    src = np.zeros((n, len(net.names)))
    # Refine the original 5 ps samples directly. No modal fit enters here.
    dq = np.roll(q, -1, axis=0) - q
    for i in range(refine):
        src[i::refine, : net.n] = -q - (i / refine) * dq
    src[:, net.n : 2 * net.n] = -src[:, : net.n]

    def curve(name):
        return np.interp(times, t, v[name])

    # Prescribe the ten I/O currents. Supply-supply mutual inductances are
    # already present in Network. Add the induced voltage from D0–31 and CLK.
    k = [net.node(f"bond{i}") for i in range(16)]
    for i, pin in enumerate(pins[:10]):
        src[:, k[i]] = curve(f"i(lbw{pin})")
    current = np.column_stack([curve(f"i(lbw{pin})") for pin in pins[16:]])
    mutual = np.array(b[profile]["L_nH"])[10:16, 16:] * 1e-9
    src[:, k[10:]] -= np.diff(current, axis=0, prepend=current[:1]) @ mutual.T / net.dt
    for pin, ground in zip(pins[16:], b["returns"], strict=True):
        # The probe is positive from the carrier ground into the signal shunt.
        node = f"cobU102_{ground}"
        assert node in net.names
        src[:, net.names[node]] -= curve(f"i(vcg{pin})")
    for i, side in enumerate("vg"):
        src[:, i * net.n : i * net.n + 3] -= curve(f"i(vavg{side})")[:, None] / 3
    dc = meta["params"]["dc"]
    expected = np.column_stack(
        [
            curve(f"pg{side}{j}") - (dc if side == "v" else 0)
            for side in "vg"
            for j in range(3)
        ]
    )
    v.clear()
    state, residual = net.integrate(src, dc_state=True)
    error = abs(state[:, [0, 1, 2, net.n, net.n + 1, net.n + 2]] - expected).max()
    out = dest / f"replay-{step:g}"
    out.mkdir(exist_ok=True)
    # local() groups its input into five equal chunks. Drop only any excess
    # history, retaining the preceding capacitor state and every scored sample.
    first = before * refine
    if first:
        net.initial = state[first - 1]
    summary = local(net, state[first:], mesh, src[first:], dc, out)
    stats = {
        "profile": profile,
        "residual": residual,
        "step_ps": step,
        "full_trace_feed_mV": float(error * 1000),
        "full_trace_local_envelope_mV": envelope_error(dest, out),
    }
    for kind in ("min", "max"):
        key = f"{kind}_V"
        stats[key] = summary[key]
        stats[f"{kind}_difference_mV"] = 1000 * (summary[key] - result["core"][key])
    write(out / "check.json", stats)
    print(dest.name, stats, flush=True)
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--step", type=float, default=1.25, choices=(5, 2.5, 1.25))
    args = ap.parse_args()
    for run in args.runs:
        check(run, args.step)
