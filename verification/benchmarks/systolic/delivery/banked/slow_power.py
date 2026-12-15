# SPDX-License-Identifier: Apache-2.0
"""Replay 43 ns high, 37 ns low from normalized extracted cycle charges."""

from unittest.mock import patch

import network
import numpy as np
import rails
import return_window
import supply
from core import BASE, read

_load = network.loads
_wave = rails.wave
_packets = rails.packets


def loads(trial, case, index, step, mesh):
    assert step == 5 and not (trial.groups or trial.advance)
    q = _load(case, index, step, mesh)
    col = list(mesh["labels"]).index("logic")
    wave = _wave(case)
    np.testing.assert_allclose(
        q[:, col].reshape(5, -1), np.tile(wave.mean(0), (5, 1)), rtol=1e-9, atol=1e-12
    )
    q[:, col] = wave.ravel()
    # Both sampled shoulders are quiet. Keep the measured residual bias in
    # the longer idle intervals, without slowing or scaling switching pulses.
    a = q.reshape(5, 8000, -1)
    b = np.empty((5, 16000, a.shape[-1]))
    # Host data can launch before the falling edge. Move the complete launch.
    serial_write = all(
        op == [1, "write"] for op in read(BASE / case / "activity.json")["sram_commands"]
    )
    j = 4800 if serial_write else 5600
    b[:, :j] = a[:, :j]
    b[:, j : j + 4000] = a[:, j : j + 1]
    b[:, j + 4000 : 12000] = a[:, j:]
    b[:, 12000:] = a[:, -1:]
    for shoulder in (a[:, j], a[:, -1]):
        assert abs(shoulder.sum(axis=1)).max() < 1e-3, shoulder.sum(axis=1)
    np.testing.assert_allclose(
        b.sum(1), a.sum(1) + 4000 * (a[:, j] + a[:, -1]), rtol=1e-11, atol=1e-12
    )
    return b.reshape(-1, a.shape[-1])


def packets(source, factor, case, net, skew, upper, profile):
    data, m = _packets(source, factor, case, net, skew, upper, profile)
    events = return_window.events(case)[0] if case == rails.READ else supply.current_events(case)
    shift = round(20e-9 / net.dt)
    result = []
    for (sl, i, px, gx, x, grad), (t, bit, edge) in zip(data, events):
        cycle, phase = divmod(t, 40)
        assert phase in (10, 12, 33) and i == bit
        delta = int(2 * cycle + (phase == 33)) * shift
        assert 0 <= sl.start + delta < sl.stop + delta <= 20 * shift
        result.append((slice(sl.start + delta, sl.stop + delta), i, px, gx, x, grad))
    assert len(result) == len(events)
    for sl, i, px, gx, x, grad in data[len(events) :]:
        # The return byte changes on rising edges only. Each 40 ns interval
        # contains its complete launch, ringdown and settled static current.
        assert case == rails.READ and sl == slice(None) and grad is None
        a = x.reshape(5, 2 * shift, -1)
        assert abs(a[:, -1] - a[:, -2]).max() < 1e-10
        b = np.empty((5, 4 * shift, a.shape[-1]))
        b[:, : 2 * shift] = a
        b[:, 2 * shift :] = a[:, -1:]
        result.append((sl, i, px, gx, b.reshape(-1, x.shape[1]), grad))
    assert len(result) == len(data)
    return result, m


def edges(dest):
    with np.load(dest / "extrema.npz") as z:
        assert np.isclose(z["time_ns"][-1], 399.995)
        phase = np.round(z["time_ns"] - 10, 7) % 80
        return {
            f"{edge}_min_V": float(z["min_V"][mask].min())
            for edge, mask in (("rise", phase < 43), ("fall", phase >= 43))
        }


def configure(st, mode, overlap=False):
    case = rails.READ if mode == "read" else "q8-step"
    if overlap:
        assert mode == "compute"
        case += "_meta-fp-mac"
    if mode != "read":
        st.enter_context(patch.object(rails, "WRITE", case))
    info = read(BASE / case / "activity.json")
    assert info["serial_mode"] == mode and info["period_ns"] == 80 and info["high_ns"] == 43
    assert (
        info["physical_duration_ps"] // 80000
        == info["duration_ps"] // 40000
        == info["clock_edges"] // 2
    )
    if mode == "compute":
        assert len(supply.current_events(case)) == 10
    if mode == "write":
        assert all(op == "write" and b == 1 for b, op in info["sram_commands"])
    st.enter_context(patch.object(rails, "demand", loads))
    st.enter_context(patch.object(rails, "wave", lambda _: None))
    st.enter_context(patch.object(rails, "packets", packets))
    st.enter_context(patch.object(supply, "edges", edges))
