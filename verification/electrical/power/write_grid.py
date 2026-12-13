"""Six-terminal RC equivalent and local voltage recovery for a write transient.

Charge remains distributed. Every nonzero capacitance contributes a dynamic
state. ngspice closes the loop through the six physical supply bonds, while
the prescribed current contribution is propagated analytically from the
original 5 ps samples. Only that six-terminal forcing is compressed.
"""

import hashlib

import numpy as np
from core import digest, read, write
from readback import range_ns
from scipy.linalg import block_diag, eigh
from scipy.signal import lfilter

FEEDS = ("pgv0", "pgv1", "pgv2", "pgg0", "pgg1", "pgg2")
DT_NS = 0.005


class Grid:
    def __init__(self, mesh, q, repeats):
        if not __debug__:
            raise ValueError("Grid verification requires Python assertions")
        assert isinstance(repeats, int) and repeats > 0
        assert len(q) > 1 and q.shape[1] == len(mesh["c"])
        assert np.isfinite(q).all() and not np.any(q[:, :3])
        assert not np.any(mesh["c"][:3]) and np.min(mesh["c"]) >= 0
        self.mesh = mesh
        # For feed voltages F and internal load J, the local supply is
        # y = A F - H (J + C dy/dt). Retain the signed conductance terms.
        dc, h, a = [], [], []
        for name in ("gv", "gg"):
            g = mesh[name]
            assert np.max(abs(g - g.T)) < 1e-7 and np.max(abs(g.sum(1))) < 1e-7
            g = (g + g.T) / 2
            resistance = np.linalg.inv(g[3:, 3:])
            transfer = -resistance @ g[3:, :3]
            dc.append(g[:3, :3] + g[:3, 3:] @ transfer)
            a.append(transfer)
            h.append(resistance)
        self.dc = block_diag(*dc)
        self.a = np.column_stack((a[0], -a[1]))
        c = mesh["c"][3:]
        s = np.diag(np.sqrt(c))[:, c > 0]
        resistance = h[0] + h[1]
        self.tau, vectors = eigh(s.T @ resistance @ s)
        assert self.tau.min() > 0
        self.transform = s @ vectors / np.sqrt(self.tau)
        self.b = self.transform.T @ self.a
        self.r = self.transform.T @ resistance
        assert np.max(abs(self.b.sum(1))) < 1e-8
        # Close the last 5 ps segment onto the first point exactly as the
        # periodic reference does. The simulator starts in DC equilibrium.
        self.active = np.flatnonzero(np.any(q[:, 3:], axis=0))
        active = q[:, 3 + self.active]
        self.q = np.vstack((np.tile(active, (repeats, 1)), active[:1]))
        self.stop = (len(self.q) - 1) * DT_NS
        self.h = self.q @ self.r[:, self.active].T
        self.error = np.zeros_like(self.h)
        # Exact first-order lag error e = h - lowpass(h) on PWL segments.
        for k, ratio in enumerate(DT_NS * 1e-9 / self.tau):
            self.error[1:, k] = lfilter(
                [-np.expm1(-ratio) / ratio],
                [1.0, -np.exp(-ratio)],
                np.diff(self.h[:, k]),
            )

    def at(self, t, full=False):
        x = np.clip(t / DT_NS, 0, len(self.q) - 1)
        i = np.minimum(x.astype(int), len(self.q) - 2)
        fraction = (x - i)[:, None]
        z = -fraction * (DT_NS * 1e-9 / self.tau)
        e = np.exp(z) * self.error[i] - np.expm1(z) * (self.h[i + 1] - self.h[i]) * (
            self.tau / (DT_NS * 1e-9)
        )
        j = self.q[i] + fraction * (self.q[i + 1] - self.q[i])
        if full:
            return j, e
        return j @ self.a[self.active] - e @ self.b

    def validate(self):
        # Compare all six port admittances and the load transfer with a direct
        # frequency-domain solve of the original VDD and VSS matrices.
        m = self.mesh
        n = len(m["c"])
        g = block_diag(m["gv"], m["gg"])
        c = np.diag(m["c"])
        cap = np.block([[c, -c], [-c, c]])
        feed = np.r_[0:3, n : n + 3]
        internal = np.setdiff1d(np.arange(2 * n), feed)
        load = np.vstack((-np.eye(n - 3), np.eye(n - 3)))
        checks = []
        for freq in (0, 1e5, 2.5e7, 5e8, 1e9, 5e9, 2e10, 1e11, 1e12):
            s = 2j * np.pi * freq
            full = g + s * cap
            y = full[np.ix_(feed, feed)]
            link = full[np.ix_(feed, internal)]
            inner = full[np.ix_(internal, internal)]
            v = np.linalg.solve(inner, np.column_stack((link.T, load)))
            weight = s * self.tau / (1 + s * self.tau)
            admittance = self.dc + self.b.T @ (weight[:, None] * self.b)
            transfer = self.a.T - self.b.T @ (weight[:, None] * self.r)
            checks.append(
                [
                    freq,
                    float(abs(y - link @ v[:, :6] - admittance).max()),
                    float(abs(link @ v[:, 6:] - transfer).max()),
                ]
            )
        assert np.max(np.asarray(checks)[:, 1:]) < 1e-8
        return checks

    def fit(self):
        # One common knot set limits the number of simulator breakpoints.
        t = np.arange(4 * (len(self.q) - 1) + 1) * (DT_NS / 4)
        y = np.vstack([self.at(t[k : k + 4096]) for k in range(0, len(t), 4096)])
        keep = [0, len(t) - 1]
        stack = [(0, len(t) - 1)]
        while stack:
            i, j = stack.pop()
            if i + 1 == j:
                continue
            u = slice(i + 1, j)
            slope = (y[j] - y[i]) / (t[j] - t[i])
            err = abs(y[u] - y[i] - (t[u] - t[i])[:, None] * slope).max(1)
            k = err.argmax()
            if err[k] > 2e-6:
                mid = i + 1 + k
                keep.append(mid)
                stack.extend([(i, mid), (mid, j)])
        idx = sorted(keep)
        knots, vals = t[idx], y[idx, :5]
        # Validate the actual five sources and their common return at 0.3125 ps.
        check = np.arange((len(self.q) - 1) * 16 + 1) * (DT_NS / 16)
        peak, q1, q2 = np.zeros((3, 6))
        for i in range(0, len(check) - 1, 4096):
            ts = check[i : i + 4097]
            exact = self.at(ts)
            fit = np.column_stack([np.interp(ts, knots, v) for v in vals.T])
            fit = np.c_[fit, -fit.sum(1)]
            peak = np.maximum(peak, abs(exact - fit).max(0))
            q1 += np.trapezoid(exact, ts, axis=0)
            q2 += np.trapezoid(fit, ts, axis=0)
        relative = (q2 - q1) / q1
        assert peak.max() < 1e-5 and abs(relative).max() < 5e-4
        return (
            knots,
            vals,
            {
                "knot_count": len(knots),
                "min_spacing_ps": float(np.diff(knots).min() * 1000),
                "peak_abs_sampled_error_A": peak.tolist(),
                "relative_charge_error": relative.tolist(),
            },
        )

    def stamps(self, knots, vals):
        # Y(s)F = Ydc F + B^T (B F - z), with tau dz/dt + z = B F.
        # The last feed is the voltage reference for every differential stamp.
        g = self.dc + self.b.T @ self.b
        ref = FEEDS[-1]
        lines = ["* Six supply feeds and all distributed RC modes"]
        for side in "vg":
            for j in range(3):
                prev = "0" if j == 0 else f"avg{side}{j - 1}"
                lines += [
                    f"Eavg{side}{j} avg{side}{j} {prev} pg{side}{j} 0 0.3333333333333333",
                    f"Favg{side}{j} pg{side}{j} 0 Vavg{side} 0.3333333333333333",
                    f".save v(pg{side}{j})",
                ]
            lines.extend(
                [
                    f"Vavg{side} avg{side}2 {side}core 0",
                    f".save i(Vavg{side}) v({side}core)",
                ]
            )
        for j, a in enumerate(FEEDS[:5]):
            for k, b in enumerate(FEEDS[:5]):
                lines.append(f"Gstatic{j}_{k} {a} {ref} {b} {ref} {g[j, k]:.16g}")
            lines.append(f"Inorton{j} {a} {ref} PWL(")
            lines.extend(
                f"+ {s:.14g}n {x:.15g}" for s, x in zip(knots, vals[:, j], strict=True)
            )
            lines[-1] += ")"
        for j, tau in enumerate(self.tau):
            node = f"mode{j}"
            lines.extend(
                [
                    f"Rmode{j} {node} 0 1",
                    f"Cmode{j} {node} 0 {tau:.16g}",
                    f".save v({node})",
                ]
            )
            for k, a in enumerate(FEEDS[:5]):
                lines.extend(
                    [
                        f"Gdrive{j}_{k} 0 {node} {a} {ref} {self.b[j, k]:.16g}",
                        f"Greturn{j}_{k} {a} {ref} {node} 0 {-self.b[j, k]:.16g}",
                    ]
                )
        return "\n".join(lines) + "\n"


def signature(mesh, q):
    h = hashlib.sha256()
    for x in (q, *(mesh[k] for k in ("gv", "gg", "c", "hv", "hg", "xy", "sizes"))):
        h.update(np.ascontiguousarray(x))
    return h.hexdigest()


def prepare(dest, mesh, q, repeats=1):
    """Write grid.inc for a 5 ps per-port load sequence. Supply bonds land on FEEDS."""
    dest.mkdir(parents=True, exist_ok=True)
    model = Grid(mesh, q, repeats)
    checks = model.validate()
    t, v, stats = model.fit()
    (dest / "grid.inc").write_text(model.stamps(t, v))
    np.savez(dest / "forcing.npz", time_ns=t, amperes=v, basis=model.b)
    meta = {
        "repeats": repeats,
        "stop_ns": model.stop,
        "modes": len(model.tau),
        "cap_nF": float(mesh["c"].sum() * 1e9),
        "tau_range_ps": (model.tau[[0, -1]] * 1e12).tolist(),
        "frequency_Hz_Y_error_S_transfer_error": checks,
        "forcing": stats,
        "inputs_sha256": signature(mesh, q),
        "grid_sha256": digest(dest / "grid.inc"),
        "forcing_sha256": digest(dest / "forcing.npz"),
    }
    write(dest / "grid-check.json", meta)
    return meta


def terminal_response(dest, mesh, q, t, waves, pins):
    """Recover all paired local terminals on native time samples, with t in ns."""
    meta = read(dest / "grid-check.json")
    assert signature(mesh, q) == meta["inputs_sha256"]
    assert digest(dest / "grid.inc") == meta["grid_sha256"]
    assert digest(dest / "forcing.npz") == meta["forcing_sha256"]
    model = Grid(mesh, q, meta["repeats"])
    assert len(pins) == 6 and len(set(pins)) == 6
    assert abs(t[0]) < 1e-10 and abs(t[-1] - model.stop) < 1e-4
    assert np.all(np.diff(t) > 0)
    with np.load(dest / "forcing.npz") as forcing:
        assert np.max(abs(model.b - forcing["basis"])) < 1e-11
        knots, amps = forcing["time_ns"], forcing["amperes"]
    # Check the entire transient, including the preceding activity.
    feed = np.column_stack([waves[x] for x in FEEDS])
    pad = np.column_stack([waves["i(vavgv)"]] * 3 + [waves["i(vavgg)"]] * 3) / 3
    bond = np.column_stack([waves[f"i(lbw{pin})"] for pin in pins])
    e1 = np.max(abs(feed[:, :3].mean(1) - waves["vcore"]))
    e2 = np.max(abs(feed[:, 3:].mean(1) - waves["gcore"]))
    z = np.column_stack([waves[f"mode{j}"] for j in range(len(model.tau))])
    delta = np.column_stack([np.interp(t, knots, v) for v in amps.T])
    fit = np.c_[delta, -delta.sum(1)]
    # All internal VDD currents have equal and opposite VSS returns by
    # construction. Check KCL on the six independent external terminals.
    f = feed - feed[:, 5, None]
    reactive = f @ model.b.T - z
    i_boundary = f @ model.dc.T + reactive @ model.b
    kcl = np.max(abs(i_boundary + fit + pad - bond))
    # Column zero of each response matrix multiplies its local reference
    # potential. The remaining columns multiply independent injections.
    levels = np.empty((len(t), 6 + len(model.a)))
    levels[:, 0] = feed[:, 0]
    levels[:, 3] = feed[:, 3]
    residual = 0.0
    for j in range(0, len(t), 2048):
        sl = slice(j, j + 2048)
        load, lag = model.at(t[sl], full=True)
        eff = (reactive[sl] - lag) @ model.transform.T
        eff[:, model.active] += load
        exact = f[sl] @ model.dc.T + eff @ model.a
        residual = max(residual, float(abs(exact + pad[sl] - bond[sl]).max()))
        levels[sl, 1:3] = exact[:, 1:3]
        levels[sl, 4:6] = exact[:, 4:6]
        levels[sl, 6:] = -eff
    assert np.isfinite(levels).all() and np.isfinite([e1, e2, kcl, residual]).all()
    return levels, (kcl, residual, e1, e2)


def recover(dest, mesh, q, t, waves, pins, start_ns=0.0):
    """Reconstruct local core voltage from the six feed terminals."""
    assert 0 <= start_ns < t[-1]
    levels, (kcl, residual, e1, e2) = terminal_response(dest, mesh, q, t, waves, pins)
    if start_ns:
        i = t.searchsorted(start_ns, side="right")
        levels = np.vstack(([np.interp(start_ns, t, x) for x in levels.T], levels[i:]))
        t = np.r_[0.0, t[i:] - start_ns]
    hv, hg = mesh["hv"], mesh["hg"]
    basis = np.ascontiguousarray(
        np.column_stack((hv[:, :3], -hg[:, :3], hv[:, 3:] + hg[:, 3:])).T
    )
    edges = np.r_[0, np.cumsum(mesh["sizes"])]
    assert len(edges) == 17 and edges[-1] < len(hv)
    lo = np.empty((len(t), 17))
    hi = np.empty_like(lo)
    where = {}
    for j in range(0, len(t), 192):
        sl = slice(j, j + 192)
        u = levels[sl] @ basis
        lo[sl] = np.minimum.reduceat(u, edges, axis=1)
        hi[sl] = np.maximum.reduceat(u, edges, axis=1)
        for name, fn, pick in [("min", np.argmin, min), ("max", np.argmax, max)]:
            r, c = np.unravel_index(fn(u), u.shape)
            value = float(u[r, c])
            if name not in where or pick(where[name]["V"], value) == value:
                state = levels[j + r]
                vdd = np.r_[state[:3], state[6:]] @ hv[c]
                vss = np.r_[state[3:6], -state[6:]] @ hg[c]
                assert abs(vdd - vss - value) < 1e-8
                where[name] = {
                    "V": value,
                    "time_ns": float(t[j + r]),
                    "xy_um": mesh["xy"][c].tolist(),
                    "probe": int(c),
                    "VDD": float(vdd),
                    "VSS": float(vss),
                }
    assert np.isfinite(lo).all() and np.isfinite(hi).all()
    np.savez_compressed(dest / "extrema.npz", time_ns=t, min_V=lo, max_V=hi)
    return {
        "core": range_ns(t, lo.min(1), hi.max(1)),
        "logic": range_ns(t, lo[:, 16], hi[:, 16]),
        "sram": range_ns(t, lo[:, :16].min(1), hi[:, :16].max(1)),
        "where": where,
        "probes": len(hv),
        "points": len(t),
        "prior_ns": start_ns,
        "residuals": {
            "modal_feed_KCL_A": float(kcl),
            "uncompressed_feed_error_A": residual,
            "v_mean_error_V": float(e1),
            "g_mean_error_V": float(e2),
        },
        "passes_current_check": bool(
            kcl < 1e-6 and residual < 1.1e-5 and max(e1, e2) < 1e-7
        ),
        "passes_voltage_screen": bool(lo.min() >= 3 and hi.max() <= 3.6),
    }
