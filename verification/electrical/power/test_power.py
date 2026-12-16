"""Closed-form transient checks independent of any routed layout."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from feedback import feed, make_grid, shift, terminals
from network import Network
from replay import current_events
from report import check_window
from screen import EXTREMA, SMOKE, TAPS, rails
from screen import check as check_case
from source_window import screen
from write_feedback import check_edges
from write_grid import Grid


def pair(c=0, dt=1e-12):
    return Network({"c": [c], "gv": [[0]], "gg": [[0]]}, dt)


class Power(unittest.TestCase):
    def test_saved_rail_limits(self):
        rails("nominal", [3.03, 3.60], [3.0, 3.63], 3.1)
        for sample in (3.029, 3.601, float("nan")):
            with self.assertRaises(ValueError):
                rails("edge", [3.05, 3.59], [3.2, 3.61], sample)
        with self.assertRaises(ValueError):
            rails("write", [3.05, 3.59], [3.1, 3.631])

    def test_scheduling_limits(self):
        good = dict.fromkeys(EXTREMA, 3.3) | dict.fromkeys(TAPS, 10.0)
        good.update(residual=0, kcl_A=0, iteration_error_V=0)
        self.assertGreater(check_case(SMOKE[0], good), 0)
        for bad in ({"residual": 1e-7}, {"kcl_A": 1e-7}, {"iteration_error_V": 1e-5},
                    {"ov_tap_margin_mV": -1}, {"rise_min_V": 3.02}, {"feed_max_V": 3.61}):
            with self.assertRaises(ValueError):
                check_case(SMOKE[0], good | bad)

    def test_overlap_control_is_required(self):
        control = ("full0", 1506, "alt")
        data = dict.fromkeys(EXTREMA, 3.3) | dict.fromkeys(TAPS, 10.0)
        data.update(residual=0, kcl_A=0, iteration_error_V=0)
        with self.assertRaises(ValueError):
            check_case(control, data)
        self.assertLess(check_case(control, data | {"min_V": 3.02}), 0)
        with self.assertRaises(ValueError):
            check_case(("full0", 1506, "hot"), data | {"min_V": 3.02})

    def test_complete_clock_pulses(self):
        window = {"window_offset_ps": 8000}
        rise = [1, 1, 1, 1, 0]
        check_window(window, {"mac": [rise, rise]})
        with self.assertRaises(ValueError):
            check_window({}, {"mac": [rise, rise]})
        with self.assertRaises(ValueError):
            check_window(window, {"mac": [rise, [1] * 5]})

    def test_write_grid_ramp(self):
        # Three 1-ohm paths in parallel to each rail. A 15 pF node has
        # a 10 ps time constant. Check its supply current mid-ramp.
        g = np.eye(4)
        g[3, 3] = 3
        g[:3, 3] = g[3, :3] = -1
        mesh = {"gv": g, "gg": g, "c": np.array([0.0, 0.0, 0.0, 15e-12])}
        q = np.zeros((6, 4))
        q[:, 3] = np.arange(6) * 0.005
        grid = Grid(mesh, q, 1)
        grid.validate()
        ps = np.array([0.0, 2.5, 10.0, 22.5])
        total = 0.001 * (ps - 10 * (1 - np.exp(-ps / 10)))
        expected = np.outer(total / 3, [1, 1, 1, -1, -1, -1])
        np.testing.assert_allclose(grid.at(ps / 1000), expected, atol=1e-13)

    def test_capture_origin(self):
        events = [(0, 32, "rise"), (23, 0, "fall"), (42, 33, "rise")]
        with patch("replay.data_events", return_value=events):
            self.assertEqual(
                current_events("capture"),
                [(10, 32, "rise"), (33, 0, "fall"), (52, 33, "rise")],
            )

    def test_receiver_crossings(self):
        t = np.arange(21.0)
        signal = np.zeros_like(t)
        signal[5:15] = 1
        edges = [(4.5, "rise"), (14.5, "fall")]

        def check(targets):
            return check_edges(t, signal, targets, [0.3, 0.5, 0.7])[0]

        self.assertTrue(check(edges))
        self.assertFalse(check([(4.5, "rise"), (14.5, "rise")]))
        self.assertFalse(check([(4.5, "rise"), (24.5, "fall")]))
        signal[10] = 0.6  # Recrosses 70% alone.
        self.assertFalse(check(edges))

    def test_periodic_alternating_words(self):
        n = pair(c=5e-9, dt=1e-9)
        for node in ("v0", "g0"):
            n.branch(n.g, node, "0", 1)
        word = np.zeros((40, 2))
        word[-3:] = [-0.01, 0.01]
        # Five words alternate A,B,A,B,A. The preceding word must be B.
        source = np.vstack([word, -word, word, -word, word])
        history = np.tile(source[:80], (20, 1))
        expected, _ = n.integrate(np.vstack([history, source]))
        actual, _ = n.integrate(source, precycles=2)
        np.testing.assert_allclose(actual, expected[-200:], atol=1e-12, rtol=0)

    def test_bus_history(self):
        # Preserve DC values, driver edge spacing and passive values.
        driver = "Vshape drive 0 PWL(0 0 2n 0 2.1n 1 42n 1 42.2n 0)\n"
        clock = "Vku KU GND PWL(\n+ 0n 0.1\n+ 1.5n 0.1\n+ 2n 1)\n"
        deck = driver * 8 + clock + clock.replace("Vku", "Vkd") + "L1 a b 3n\n"
        delayed = shift(deck, 81.5)
        self.assertEqual(delayed.count("PWL(0 0 83.5n 0 83.6n 1 123.5n 1 123.7n 0)"), 8)
        self.assertEqual(delayed.count("+ 0n 0.1\n+ 83n 0.1\n+ 83.5n 1"), 2)
        self.assertTrue(delayed.endswith("L1 a b 3n\n"))
        with self.assertRaises(AssertionError):
            shift(deck[len(driver) :], 81.5)

    def test_grid_current_check(self):
        # Two rails, each with three 1-ohm paths into one internal tap.
        g = np.eye(4)
        g[:3, 3] = g[3, :3] = -1
        g[3, 3] = 3
        mesh = {"gv": g, "gg": g, "c": np.zeros(4), "hv": np.eye(4), "hg": np.eye(4)}
        waves = {}
        for side, supply, drop, first in [("v", 3.3, 0.01, 0), ("g", 0, -0.01, 3)]:
            waves[side + "core"] = np.full(2, supply)
            waves[f"i(vavg{side})"] = np.zeros(2)
            for i in range(3):
                waves[f"pg{side}{i}"] = np.full(2, supply)
                waves[f"i(lbw{first + i})"] = np.full(2, drop)
            waves[f"pg{side}3"] = np.full(2, supply - drop)
        _, ok = terminals(mesh, waves, list(range(6)))
        self.assertLess(ok["pair_error_A"], 1e-12)
        # Keep feed currents consistent, but introduce a 3 µA internal imbalance.
        waves["pgg3"][1] += 1e-6
        for i in range(3, 6):
            waves[f"i(lbw{i})"][1] -= 1e-6
        _, bad = terminals(mesh, waves, list(range(6)))
        self.assertEqual(bad["samples_above_1uA"], 1)
        self.assertAlmostEqual(bad["pair_error_A"], 3e-6, places=12)

    def test_reciprocal_pad_and_grid(self):
        # Split the external resistances across three symmetric bonds per rail.
        # The two average rails see 3/3 + 6/3 = 3 ohms in series. The pad
        # load is nonlinear to exercise both directions of the transformer.
        grid = np.eye(4)
        grid[:3, 3] = grid[3, :3] = -1
        grid[3, 3] = 3
        lines = [
            "three feeds per side",
            "Vsrc src 0 3.3",
            "Icore pgv3 pgg3 0.01",
            "Bpad vcore gcore I=0.003*v(vcore,gcore)^2",
        ]
        for side, ref, r in [("v", "src", 3), ("g", "0", 6)]:
            for i in range(3):
                lines.append(f"R{side}{i} {ref} pg{side}{i} {r}")
            feed(lines, side, grid)
        lines.extend(
            [
                ".save v(vcore) v(gcore)",
                ".control",
                "op",
                "set wr_singlescale",
                "set numdgt=14",
                "wrdata dc v(vcore) v(gcore) v(pgv3) v(pgg3)",
                "quit",
                ".endc",
                ".end",
            ]
        )
        with tempfile.TemporaryDirectory() as name:
            d = Path(name)
            (d / "test.cir").write_text("\n".join(lines) + "\n")
            subprocess.run(
                ["ngspice", "-n", "-b", "test.cir"],
                cwd=d,
                capture_output=True,
                check=True,
            )
            _, v, g, tap_v, tap_g = np.loadtxt(d / "dc")
        avg = v - g
        current = 0.01 + 0.003 * avg**2
        self.assertAlmostEqual(v, 3.3 - current, places=6)
        self.assertAlmostEqual(g, 2 * current, places=6)
        self.assertAlmostEqual(tap_v - tap_g, avg - 2 * 0.01 / 3, places=6)

    def test_signed_grid_and_load(self):
        g = np.array([[1.0, -1.0, 0.0], [-1.0, 1.0, 0.0], [0.0, 0.0, 0.0]])
        m = {"gv": g, "gg": g, "c": np.array([0.0, 0.0, 1e-12])}
        t = np.linspace(0.0, 1.0, 101)
        q = np.zeros((len(t), 3))
        q[:, 2] = 0.001 * np.sin(np.pi * t) ** 2
        inc = make_grid(m, t, q)
        self.assertIn("Cpg2 pgv2 pgg2", inc)
        self.assertEqual(inc.count("Ipg"), 1)
        # An outer product gives a passive matrix with a *positive* off-diagonal.
        lines = []
        feed(lines, "v", np.outer([1.0, 1.0, -2.0], [1.0, 1.0, -2.0]))
        self.assertIn("Gpgv1_0 pgv1 pgv0 pgv1 pgv0 -1", lines)

    def test_source_window(self):
        def run(v):
            return {
                "proof": {"netlist_sha256": "same", "held_crc": 7},
                "solver": "reference",
                "simulator_sha256": "test",
                "pex_sha256": {"pad.inc": "test-model"},
                "diagnostic_only": False,
                "source_V": v,
                "ring_raw": {"min_V": v - 0.32, "max_V": v + 0.33},
                "runs": dict.fromkeys(range(4)),
            }

        low, high, mid = map(run, [3.294495, 3.442, 3.31])
        result = screen(low, high, mid)
        self.assertAlmostEqual(result["io_two_point_interpolation"]["width_mV"], -20)
        self.assertTrue(result["interior_check"]["both_limits_exceeded"])
        self.assertAlmostEqual(result["interior_check"]["min_error_mV"], 0)
        with self.assertRaises(AssertionError):
            screen(low, high, {**mid, "solver": "other"})
        with self.assertRaises(AssertionError):
            screen(low, {**high, "proof": {}}, mid)
        low["ring_raw"] = {"min_V": 3.11, "max_V": 3.36}
        high["ring_raw"] = {"min_V": 3.25, "max_V": 3.52}
        result = screen(low, high)
        self.assertEqual(
            result["io_limit_met_at_both_sources"], {"minimum": True, "maximum": True}
        )
        self.assertAlmostEqual(
            result["io_two_point_interpolation"]["width_mV"], 147.505
        )
        self.assertAlmostEqual(result["source_shift_preserving_spread"]["width_mV"], 0)
        high["ring_raw"]["max_V"] = 3.72
        self.assertLess(
            screen(low, high)["io_two_point_interpolation"]["max_source_V"], 3.442
        )
        low["ring_raw"]["max_V"] = 3.65
        with self.assertRaises(AssertionError):
            screen(low, high)

    def test_paired_rc_step(self):
        # Unequal VDD/VSS resistances. The across-rail C sees their sum.
        n = pair(c=5e-12, dt=1e-12)
        n.branch(n.g, "v0", "0", 1 / 3)
        n.branch(n.g, "g0", "0", 1 / 2)
        src = np.tile([-0.01, 0.01], (256, 1))
        z, _ = n.integrate(src)
        x = (1 - (25 / 26) ** np.arange(1, 257))[:, None]
        self.assertTrue(np.allclose(z, x * [-0.03, 0.02], atol=1e-11, rtol=0))
        zz, _ = n.integrate(src, dc_state=True)
        self.assertTrue(np.allclose(zz, [-0.03, 0.02], atol=1e-11, rtol=0))

    def test_mutual_polarity(self):
        # Prescribe a ramp into the first bond and force zero current in
        # its open neighbour. Induced drop must be M dI/dt, with signed M.
        for mutual in (-0.25, 0.25):
            n = pair(dt=10e-12)
            k = n.series("b0", "0", "v0")
            n.series("b1", "0", "g0")
            n.c[k : k + 2, k : k + 2] = 1e-9 * np.array([[1, mutual], [mutual, 1]])
            src = np.zeros((100, 4))
            src[:, 0] = -np.arange(100) * 1e-4
            z, _ = n.integrate(src)
            self.assertTrue(
                np.allclose(z[1:, :2], [-0.01, -0.01 * mutual], atol=1e-12, rtol=0)
            )
            self.assertTrue(np.allclose(z[:, 2:], -src[:, :2], atol=1e-12, rtol=0))

    def test_periodic_initial_current(self):
        n = pair(c=5e-9, dt=1e-9)
        n.branch(n.g, "v0", "0", 1 / 3)
        n.branch(n.g, "g0", "0", 1 / 2)
        src = np.zeros((40, 2))
        src[10:20] = [-0.01, 0.01]
        expected, _ = n.integrate(np.tile(src, (30, 1)))
        z, _ = n.integrate(src, precycles=1)
        np.testing.assert_allclose(z, expected[-40:], atol=1e-12, rtol=0)
        np.testing.assert_allclose(z[-1], n.initial, atol=1e-12, rtol=0)


if __name__ == "__main__":
    unittest.main()
