# SPDX-License-Identifier: Apache-2.0
"""Sanity checks for the extra RC branches, independent of the private layout."""

import unittest
from types import SimpleNamespace

import numpy as np
from dispersive import integrate
from fill import fit


class TestFiller(unittest.TestCase):
    def test_fit(self):
        freq = np.geomspace(1e6, 1e10, 30)
        s = 2j * np.pi * freq * 1e-9
        measured = 2.0 + 3.0 / (1 + s * 0.08) + 11.0 / (1 + s * 2.7)
        model = fit(freq, measured.real, (measured * s).real)
        np.testing.assert_allclose(model, (2.0, 3.0, 11.0, 80.0, 2700.0), rtol=1e-10)

    def test_companion(self):
        # Two local rails with separate finite source and return resistances.
        # Compare the companion against explicit series-R, shunt-C nodes.
        dt = 5e-12
        g = np.array([[2.0, 0.0], [0.0, 3.0]])
        c = np.array([[1.0, -1.0], [-1.0, 1.0]]) * 30e-12
        drive = np.repeat([[0.014, -0.01], [0.16, -0.124], [0.0, 0.0]], 40, axis=0)
        poles = [(np.array([8e-12]), 150e-12), (np.array([65e-12]), 6e-9)]
        net = SimpleNamespace(n=1, dt=dt, g=g, c=c, names=["v", "g"])
        src = drive.copy()
        state, residual = integrate(net, src, True, branches=poles)
        self.assertLess(residual, 1e-10)
        G, C = np.pad(g, (0, 2)), np.pad(c, (0, 2))
        for i, (cap, tau) in enumerate(poles, 2):
            for a, b, m, x in [(0, i, G, cap[0] / tau), (i, 1, C, cap[0])]:
                u = np.eye(4)[a] - np.eye(4)[b]
                m += x * np.outer(u, u)
        v = np.linalg.solve(G, np.r_[drive[0], 0, 0])
        for i, row in enumerate(drive):
            v = np.linalg.solve(G + C / dt, np.r_[row, 0, 0] + C @ v / dt)
            np.testing.assert_allclose(state[i], v[:2], rtol=0, atol=1e-12)
            current = sum(c[0] / t * (v[0] - v[k]) for k, (c, t) in enumerate(poles, 2))
            np.testing.assert_allclose(src[i], row + np.array([-current, current]), rtol=0, atol=1e-12)


if __name__ == "__main__":
    unittest.main()
