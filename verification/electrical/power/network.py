"""Backward-Euler simulation of the reduced core, I/O ring, package and board.

Solve for excursions relative to each rail's bias. Supply-bond currents are
positive towards the die. Core ports precede all external nodes and branches.
"""

import re

import numpy as np
from core import MODELS, OUT, digest, ir, read


class Network:
    def __init__(self, mesh, dt):
        self.dt = dt
        self.n = len(mesh["c"])
        self.names = {
            f"{side}{i}": j * self.n + i
            for j, side in enumerate("vg")
            for i in range(self.n)
        }
        self.g = np.zeros((850, 850))
        self.c = np.zeros_like(self.g)
        self.g[: self.n, : self.n] = mesh["gv"]
        self.g[self.n : 2 * self.n, self.n : 2 * self.n] = mesh["gg"]
        for i, c in enumerate(mesh["c"]):
            self.branch(self.c, f"v{i}", f"g{i}", c)

    def node(self, name):
        if name in ("0", "mbU12_6", "mbU11_8"):
            return None
        return self.names.setdefault(name, len(self.names))

    def branch(self, matrix, a, b, value):
        i, j = self.node(a), self.node(b)
        if i is not None:
            matrix[i, i] += value
        if j is not None:
            matrix[j, j] += value
        if i is not None and j is not None:
            matrix[i, j] -= value
            matrix[j, i] -= value

    def series(self, name, a, b):
        k = self.node(name)
        for terminal, sign in ((a, 1), (b, -1)):
            j = self.node(terminal)
            if j is not None:
                self.g[j, k] += sign
                self.g[k, j] -= sign
        return k

    def baseline(self, report):
        """The prior six-wire series model. Compare against the independent archived solution."""
        board = ir.board_model()["meshes"]["tight"]
        z = report["bond_wires"]
        direction = np.r_[np.ones(3), -np.ones(3)]
        r = np.diag(z["resistance_ohm"])
        r[:3, :3] += board["positive_ohm"]
        r[3:, 3:] += board["ground_ohm"]
        l = np.asarray(z["coupled_partial_nH"]) * 1e-9 * np.outer(direction, direction)
        inds = [
            self.series(f"bond{i}", "0", f"{side}{k}")
            for i, (side, k) in enumerate((s, k) for s in "vg" for k in range(3))
        ]
        self.g[np.ix_(inds, inds)] = r
        self.c[np.ix_(inds, inds)] = l

    def package(
        self, profile, contact_nh=0.6, bypass_nf=47.0, cscale=1.0, forced=False
    ):
        p = MODELS
        b = read(p / "bonds.json")
        assert b[
            "gds"
        ] == "641edfec944fa90b20a4822013bb64e41b2e51ec824438869e42c142be0f27bd" and b[
            "pins"
        ][10:16] == list(ir.bond_geometry.PINS)
        assert b["cob"] == digest(ir.bond_geometry.BOARD)
        assert np.linalg.eigvalsh(b[profile]["L_nH"])[0] > 0
        lines = (p / "deck.cir").read_text().split(".subckt out0")[0].splitlines()
        # Same physical board as the simultaneous-switching deck.
        assert sum(line.startswith("Rir") for line in lines) == 4890
        assert sum(line.startswith("Cir") for line in lines) == 228
        for line in lines:
            if not re.match(
                r"^(R(?:dc|con|dec)\d+ |L(?:dec|con)\d+ |C(?:dec|fing)\d+ )", line
            ):
                continue
            name, a, z, v = line.split()
            if name.startswith("R"):
                self.branch(self.g, a, z, 1 / float(v))
            elif name.startswith("L"):
                j = self.series(name, a, z)
                self.c[j, j] = 1e-9 * (
                    contact_nh if name.startswith("Lcon") else float(v[:-1])
                )
            else:
                self.branch(
                    self.c,
                    a,
                    z,
                    bypass_nf * 1e-9
                    if name.startswith("Cdec")
                    else float(v[:-1]) * 1e-12,
                )
        inds = []
        for i, n in enumerate(b["pins"][:16]):
            die = (
                f"bp{n}"
                if i < 5
                else f"bn{n}"
                if i < 10
                else f"v{i - 10}"
                if i < 13
                else f"g{i - 13}"
            )
            if forced and i < 10:
                die = "0"
            elif self.n == 1:
                die = "v0" if i < 13 else "g0"
            inds.append(self.series(f"bond{i}", f"cobU102_{n}", die))
        self.g[np.ix_(inds, inds)] = np.diag(b[profile]["R85_ohm"][:16])
        self.c[np.ix_(inds, inds)] = np.array(b[profile]["L_nH"])[:16, :16] * 1e-9
        if forced:
            # Current-driven I/O ports. The prescribed currents still induce
            # voltages in the six core bonds via the off-diagonal L terms.
            self.c[inds[:10], :] = 0.0
            self.g[inds[:10], :] = 0.0
            self.g[inds[:10], inds[:10]] = 1.0
            return
        # Keep all rail positions even for quiet pads. Nominal three-port
        # bi_24t proxy from the idle-pad AC extraction in the package deck.
        cp, cg, cm = [
            float(
                next(s for s in lines if s.startswith("Cin" + x + "1 ")).split()[3][:-1]
            )
            for x in "PND"
        ]
        for line in lines:
            if line.startswith("Rir"):
                _tag, u, v, value = line.split()
                self.branch(self.g, u, v, 1 / float(value))
            elif line.startswith("Cir"):
                _tag, u, v, value = line.split()
                self.branch(self.c, u, v, float(value[:-1]) * 1e-12 * cscale)
        for i, (nm, kind) in enumerate(b["positions"], 1):
            if kind in ("bi_24t", "in_s", "in_c"):
                self.branch(self.c, f"vp{i}", f"vn{i}", cm * 1e-12 * cscale)
                for j in range(3):
                    for side, value in [("vp", cp), ("vn", cg)]:
                        self.branch(
                            self.c, side + str(i), f"g{j}", value / 3 * 1e-12 * cscale
                        )
            elif kind in ("dvdd", "dvss", "asig_5p0"):
                self.branch(
                    self.c,
                    f"vp{i}",
                    f"vn{i}",
                    (17.6337 if kind == "asig_5p0" else 1.9593) * 1e-12 * cscale,
                )
        for i in range(1, 5):
            self.branch(self.c, f"cp{i}", f"cn{i}", 38.0975e-12 * cscale)
        for i in range(3):
            self.branch(self.c, f"v{i}", f"g{i}", 2 * 1.9593e-12 * cscale)

    def integrate(self, source, dc_state=False, precycles=0):
        n = len(self.names)
        assert n <= len(self.g)
        g = self.g[:n, :n]
        d = self.c[:n, :n] / self.dt
        # Reduce to columns that actually store energy and are driven.
        dyn = np.flatnonzero(np.any(d, axis=0))
        active = np.flatnonzero(np.any(source, axis=0))
        # Solve directly for the state and drive columns. Forming an inverse
        # amplifies roundoff on the fine-grid replay of the bypass capacitors.
        rhs = np.column_stack((d[:, dyn], np.eye(n)[:, active]))
        step = np.linalg.solve(g + d, rhs)
        h = np.ascontiguousarray(step[:, :len(dyn)])
        u = np.ascontiguousarray(step[:, len(dyn):])
        v = np.empty_like(source)
        drive = np.ascontiguousarray(source[:, active])
        initial = np.linalg.solve(g, source[0]) if dc_state else np.zeros(n)
        if precycles:
            # Start at the same phase as the first sample. With five
            # alternating words the last two would reverse the pattern.
            assert not dc_state and precycles in range(1, 6)
            period = round(precycles * 40e-9 / self.dt)
            assert period <= len(drive)
            for stim in drive[:period]:
                initial = h @ initial[dyn] + u @ stim
            transfer = np.linalg.matrix_power(h[dyn], period)
            initial[dyn] = np.linalg.solve(np.eye(len(dyn)) - transfer, initial[dyn])
            assert np.isfinite(initial).all()
        self.initial = initial
        last = initial
        for k, stim in enumerate(drive):
            last = h @ last[dyn] + u @ stim
            v[k] = last
        assert np.isfinite(v).all()
        # A posteriori check of every KCL and inductor equation at sampled steps.
        k = np.r_[0, np.arange(1, len(v), 97), len(v) - 1]
        old = v[k - 1].copy()
        old[0] = initial
        check = v[k] @ g.T + (v[k] - old) @ d.T - source[k]
        residual = float(abs(check).max())
        assert residual < 1e-7, residual
        return v, residual


def loads(case, index, step, mesh):
    q = np.load(OUT / case / f"current-{index}.npz")["values"]
    if step < 5:
        # Refine only the network integration. Preserve the original 5 ps
        # samples, use a linear intermediate waveform and conserve charge.
        n = int(5 / step)
        assert n * step == 5
        refined = np.empty((len(q) * n, q.shape[1]))
        nxt = np.roll(q, -1, axis=0)
        for j in range(n):
            refined[j::n] = q + (nxt - q) * (j / n)
        assert np.allclose(refined.mean(axis=0), q.mean(axis=0), rtol=1e-10, atol=1e-14)
        q = refined
    else:
        q = q.reshape(int(200000 // step), int(step // 5), -1).mean(axis=1)
    i = np.zeros((len(q), len(mesh["c"])))
    i[:, 3:19] = q[:, :16]
    i[:, list(mesh["labels"]).index("logic") :] = q[:, 16:]
    return i


def inject(net, case, index, step, mesh):
    i = loads(case, index, step, mesh)
    z = np.zeros((len(i), len(net.names)))
    z[:, : net.n] = -i
    z[:, net.n : 2 * net.n] = i
    return z


def local(net, state, mesh, src, dc, out, keep_currents=False):
    """Reconstruct both supplies at every observed core terminal; preserve local pairing."""
    n = net.n
    v, g = state[:, :n], state[:, n : 2 * n]
    d = np.diff(
        v - g, axis=0, prepend=(net.initial[:n] - net.initial[n : 2 * n])[None, :]
    ) * (mesh["c"] / net.dt)
    # Interior injections exclude loads placed directly on feed ports.
    u = src[:, 3:n] - d[:, 3:]
    vport = v[:, :3] @ mesh["gv"][:3, :3].T + v[:, 3:] @ mesh["gv"][:3, 3:].T
    gport = g[:, :3] @ mesh["gg"][:3, :3].T + g[:, 3:] @ mesh["gg"][:3, 3:].T
    assert abs(u.sum(axis=1) + vport.sum(axis=1)).max() < 1e-7
    assert abs(-u.sum(axis=1) + gport.sum(axis=1)).max() < 1e-7
    hv, hg = mesh["hv"], mesh["hg"]
    basis = np.ascontiguousarray(
        np.column_stack([hv[:, :3], -hg[:, :3], hv[:, 3:] + hg[:, 3:]]).T
    )
    levels = np.column_stack([v[:, 0], vport[:, 1:], g[:, 0], gport[:, 1:], u])
    sizes = mesh["sizes"]
    edges = np.r_[0, np.cumsum(sizes)]
    lo = np.empty((len(v), 17))
    hi = np.empty_like(lo)
    for j in range(0, len(v), 192):
        sl = slice(j, j + 192)
        x = levels[sl] @ basis
        lo[sl] = np.minimum.reduceat(x, edges, axis=1) + dc
        hi[sl] = np.maximum.reduceat(x, edges, axis=1) + dc
    assert np.isfinite(lo).all() and np.isfinite(hi).all()
    k = np.unravel_index(lo.argmin(), lo.shape)[0]
    j = int((levels[k] @ basis).argmin())
    vmin = dc + np.r_[levels[k, :3], u[k]] @ hv[j]
    gmax = np.r_[levels[k, 3:6], -u[k]] @ hg[j]
    assert abs(vmin - gmax - lo.min()) < 1e-7
    t = np.arange(len(v)) * net.dt * 1e9
    np.savez_compressed(
        out / "extrema.npz",
        time_ns=t,
        min_V=lo,
        max_V=hi,
        feed_pos_V=dc + v[:, :3],
        feed_neg_V=g[:, :3],
    )
    if keep_currents:
        np.savez_compressed(
            out / "injections.npz", internal_A=u, positive_A=vport, negative_A=gport
        )
    return {
        "mean_core_mA": float(vport.sum(axis=1).mean() * 1000),
        "min_V": float(lo.min()),
        "max_V": float(hi.max()),
        "min_sram_V": float(lo[:, :16].min()),
        "min_logic_V": float(lo[:, 16].min()),
        "worst_ns": float(t[k]),
        "worst_xy_um": mesh["xy"][j].tolist(),
        "local_vdd_V": float(vmin),
        "local_vss_V": float(gmax),
        "source_V": dc,
        "cycles_min_V": lo.reshape(5, -1, 17).min(axis=(1, 2)).tolist(),
        "sram_min_V": lo[:, :16].min(axis=0).tolist(),
        "feed_abs_mean_mA": (np.abs(np.c_[vport, gport]).mean(axis=0) * 1e3).tolist(),
    }
