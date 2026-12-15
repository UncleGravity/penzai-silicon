# SPDX-License-Identifier: Apache-2.0
"""Check the nonlinear burst with remote levels or an independent wire-current replay."""

from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

import network
import numpy as np
import rail_fixture
import split_supply
from core import read
from guard import READ, checked, read_events


def receiver_levels(t, v):
    _, seq = read_events(READ)
    traces = np.array([v[f"rx{bit}"] for bit in range(11)])
    for bit, trace in enumerate(traces):
        for sample in range(32, 200, 40):
            word = next(word for stamp, word in reversed(seq) if stamp <= sample) | 0x400
            level = np.interp(sample, t, trace)
            assert level > 2 if word >> bit & 1 else level < 0.8, (sample, bit, level)
        expected = [int(ts // 40) for (_, a), (ts, b) in pairwise(seq) if (a ^ b) >> bit & 1]
        for threshold in (0.8, 1.5, 2.0):
            edges = (t[np.flatnonzero(np.diff(trace >= threshold))] // 40).astype(int).tolist()
            assert edges == expected, (bit, threshold, edges, expected)
    return [float(traces.min()), float(traces.max())]


def replay(src, mesh, q, dc, t, v, step):
    """Same linear check as schedule-spice, using the selected mesh and current pulses."""
    import source_ac

    checked(src / "bonds.json")
    checked(src / "ready.json")
    b = read(src / "bonds.json")
    inductance = np.array(read(src / "ready.json")["L_nH"]) * 1e-9
    assert inductance.shape == (50, 50) and np.linalg.eigvalsh(inductance).min() > 0
    with split_supply.separate():
        net = source_ac.Feed(mesh, step * 1e-12)
        net.package("center", contact_nh=0.6, bypass_nf=47.0, forced=True)
        net.source(*source_ac.cases[rail_fixture.SHORT])
    ix = [net.node(f"bond{i}") for i in range(16)]
    core = ix[10:16]
    net.g[np.ix_(core, core)] = np.diag(b["center"]["R85_ohm"][10:16])
    net.c[np.ix_(core, ix)] = inductance[10:16, :16]
    factor = round(5 / step)
    assert factor * step == 5 and len(q) == 40000
    at = np.arange(len(q) * factor) * step * 0.001
    source = np.zeros((len(at), len(net.names)))
    n = net.n
    delta = np.roll(q, -1, axis=0) - q
    for i in range(factor):
        source[i::factor, :n] = -q - (i / factor) * delta
    source[:, n : 2 * n] = -source[:, :n]

    def sample(signal):
        return np.interp(at, t, v[signal])

    # Force the I/O and signal wire currents. Solve the six core wires and
    # every internal grid voltage again with the unreduced lumped network.
    wire = np.column_stack([sample(f"i(lbw{p})") for p in b["pins"]] + [sample("i(lready)")])
    source[:, ix[:10]] = wire[:, :10]
    slew = np.diff(wire[:, 16:], axis=0, prepend=wire[:1, 16:])
    source[:, core] -= slew @ inductance[10:16, 16:].T / net.dt
    for p, pin in zip(b["returns"], b["pins"][16:], strict=True):
        source[:, net.names[f"cobU102_{p}"]] -= sample(f"i(vcg{pin})")
    source[:, net.names["cobU102_56"]] -= sample("i(vreturn)")
    for i, rail in enumerate("vg"):
        source[:, i * n : i * n + 3] -= sample(f"i(vavg{rail})")[:, None] / 3
    state, error = net.integrate(source, dc_state=True)
    assert error < 1e-7
    with TemporaryDirectory() as tmp:
        return network.local(net, state, mesh, source, dc, Path(tmp))


def check_write(src, mesh, q, dc, t, v, extrema):
    for ps in (1.25, 0.625):
        voltages = replay(src, mesh, q, dc, t, v, ps)
        delta = max(abs(extrema[key] - voltages[key]) for key in ("min_V", "max_V")) * 1000
        if delta < 0.35:
            return {"step_ps": ps, "replay_error_mV": delta}
    raise ValueError(f"Write replay disagrees by {delta:.4f} mV")
