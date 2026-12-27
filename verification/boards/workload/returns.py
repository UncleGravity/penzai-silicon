# SPDX-License-Identifier: Apache-2.0
"""P4 U17 supply sensitivity and the separate static J5.2 bias check."""

import numpy as np


def response(rises, period, nf, nh, ohm=0.020):
    """Impulse charge into C, replenished by a stiff source through R + L.

    Each rising output draws 3.3 V × (60 + 33) pF. Group the eight possible
    edges at the same instant. Feed impedance and effective C are hypotheses.
    This isolates the low-frequency response. It omits ESR/ESL of C78, package,
    pull current, other loads, regulator dynamics and logic feedback.
    """
    a = ohm / (2 * nh)
    b = np.sqrt(1 / (nh * nf) - a * a)
    pole = complex(-a, b)
    # Collapse long idle gaps after the decaying response reaches exp(-20).
    edges = np.flatnonzero(rises)
    if not len(edges):
        return {"droop_mV": 0.0, "rebound_mV": 0.0, "droop_after_clock": None}
    memory = int(np.ceil(20 / (a * period)))
    ticks = np.cumsum(np.minimum(np.diff(edges, prepend=edges[0]), memory))
    pulses = np.zeros(ticks[-1] + 1)
    pulses[ticks] = rises[edges] * (3.3 * 93 / nf)  # pC/nF = mV
    kernel = (1 - 1j * a / b) * np.exp(pole * period * np.arange(memory))
    state = np.convolve(pulses, kernel)[ticks]
    # The voltage deficit after each impulse is Re(state * exp(pole*t)).
    # Check both sides of the impulse and the first trough and crest before
    # the next event. Later extrema in this interval decay exponentially.
    gap = np.diff(edges, append=len(rises)) * period
    low = state.real - pulses[ticks]
    high = state.real.copy()
    phase = -np.arctan(a / b) - np.angle(state)
    for angle, dest, fn in ((phase, high, np.maximum), (phase + np.pi, low, np.minimum)):
        t = (angle % (2 * np.pi)) / b
        fn(dest, (state * np.exp(pole * t)).real, out=dest, where=t <= gap)
    return {
        "droop_mV": round(float(high.max()), 3),
        "rebound_mV": round(float(-low.min()), 3),
        "droop_after_clock": int(edges[high.argmax()]),
    }


def steady():
    """Worst-direction P4 resistors and 65 °C drift, positive FPGA leakage."""
    rs = 28 * 0.99 * (1 - 65 * 100e-6)
    rp = 2200 * 1.01 * (1 + 65 * 200e-6)
    high = (3.3495 + rs * 15e-6) / (1 + rs / rp)
    limit = 1000 * (3.135 + 0.2 - high)
    return {
        "offset_limit_mV": round(limit, 3),
        "headroom_mV": {mv: round(limit - mv, 3) for mv in (0, 20, 30)},
    }
