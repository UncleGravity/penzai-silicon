# SPDX-License-Identifier: Apache-2.0
"""Backward-Euler companion for the measured lossy filler branches."""

import numpy as np


def integrate(net, source, dc_state=False, *, branches):
    assert dc_state
    dt = net.dt
    n = len(net.names)
    g = net.g[:n, :n]
    d = net.c[:n, :n] / dt
    # Each local series RC contributes y*(Vdd-Vss-Vcap_previous).
    tau = np.array([t for c, t in branches])[:, None]
    caps = np.stack([c for c, t in branches])
    a = np.flatnonzero(caps.sum(0))
    b = a + net.n
    alpha = dt / (tau + dt)
    y = caps[:, a] / (tau + dt)
    assert np.all(y >= 0) and np.all((alpha > 0) & (alpha <= 1))
    m = g + d
    for i, j, sign in ((a, a, 1), (b, b, 1), (a, b, -1), (b, a, -1)):
        m[i, j] += sign * y.sum(0)
    dyn = np.flatnonzero(np.any(d, axis=0))
    active = np.flatnonzero(np.any(source, axis=0))
    eye = np.eye(n)
    K = np.linalg.solve(m, np.column_stack((d[:, dyn], eye[:, active], eye[:, a] - eye[:, b])))
    h, u, jump = map(np.ascontiguousarray, np.split(K, [len(dyn), len(dyn) + len(active)], axis=1))
    initial = net.initial = np.linalg.solve(g, source[0])
    last = initial
    vc = np.broadcast_to(initial[a] - initial[b], y.shape).copy()
    drive = np.ascontiguousarray(source[:, active])
    v = np.empty_like(source)
    current = np.empty((len(v), len(a)))
    for k, stim in enumerate(drive):
        z = h @ last[dyn] + u @ stim + jump @ (y * vc).sum(0)
        dv = (z[a] - z[b]) - vc
        current[k] = (y * dv).sum(0)
        vc += alpha * dv
        last = v[k] = z
    assert np.isfinite(v).all()
    # Hand off the actual per-zone branch current to network.local for
    # reconstruction, alongside the ideal C registered in mesh['c'].
    source[:, a] -= current
    source[:, b] += current
    k = np.r_[0, np.arange(1, len(v), 97), len(v) - 1]
    old = v[k - 1].copy()
    old[0] = initial
    residual = float(np.abs(v[k] @ g.T + (v[k] - old) @ d.T - source[k]).max())
    assert residual < 1e-7, residual
    return v, residual
