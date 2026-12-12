"""Fast checks for the waveform and deck guards. No design files or tools needed."""

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyse import captured_receiver, duration, edges, read, receiver
from study import data_edges


class ScreenTests(unittest.TestCase):
    def test_edges_and_duration(self):
        t = np.array([0.0, 1.0, 2.0, 3.0])
        x = np.array([0.0, 1.0, 0.5, 0.0])
        self.assertEqual(edges(t, x, 0.5), [0.5, 2.0])
        self.assertEqual(duration(t, x, 0.5), 1.5)
        self.assertEqual(duration(t, -x, -0.5), 1.5)
        self.assertEqual(duration(t, x, 2.0), 0.0)

    def test_reject_re_crossing(self):
        t = np.array([0.0, 12.0, 13.0, 14.0, 15.0, 54.0, 55.0])
        x = np.array([0.0, 0.0, 3.0, 3.0, 3.0, 3.0, 0.0])
        self.assertTrue(receiver(t, x, "pulse")["logic"])
        x[3] = 1.98
        self.assertFalse(receiver(t, x, "pulse")["logic"])

    def test_captured_levels(self):
        t = np.array([0., 8., 9., 15., 16., 39., 48., 49., 61.])
        for value in range(8):
            a, b, c = bits = [(value >> j) & 1 for j in range(3)]
            x = 3.3 * np.array([a, a, b, b, b, b, b, c, c])
            self.assertTrue(captured_receiver(t, x, bits)["logic"])
            self.assertFalse(captured_receiver(t, x, [a, 1-b, c])["logic"])
            x[3] = 1.5
            self.assertFalse(captured_receiver(t, x, bits)["logic"])

    def test_refuse_partial(self):
        src = Mock()

        def child(name):
            obj = Mock()
            obj.read_text.return_value = "tran simulation(s) aborted"
            return obj

        src.__truediv__ = Mock(side_effect=child)
        with self.assertRaisesRegex(ValueError, "Aborted"):
            read(src)

    def test_remove_ready_during_read(self):
        body = (
            "Vshape drive 0 PWL(0 0 4n 0 4.1n 1 24n 1 24.1n 0)\nBdata a gcore V=v(drive)*v(vcore,gcore)\n"
            * 8
            + "Edata a gcore vcore gcore 1\n" * 2
            + ".subckt out10 vcore vio vg rx pad gcore land cg oe\nEdata a gcore vcore gcore 0\n"
        )
        p = SimpleNamespace(
            pattern="routed",
            skew=1.6,
            delay_bits=[0, 4, 5, 6],
            clock_anchor=5.0,
            series=47.0,
        )
        v = {"ramps_ns": [[0.08, 0.08]] * 8, "arrival_ns": [[3.0, 3.0]] * 8}
        text = data_edges(body, p, v)
        self.assertEqual(text.count("Vshape drive 0 PWL(0 0 7.95n"), 4)
        self.assertEqual(text.count("Vshape drive 0 PWL(0 0 9.55n"), 4)
        self.assertEqual(text.count("Edata a gcore vcore gcore 1"), 1)
        p.irq_high = True
        for pattern in ["routed", "quiet"]:
            p.pattern = pattern
            text = data_edges(body, p, v)
            self.assertEqual(text.count("Edata a gcore vcore gcore 1"), 2)
            self.assertIn(
                ".subckt out10 vcore vio vg rx pad gcore land cg oe\nEdata a gcore vcore gcore 1",
                text,
            )
        p.irq_high = False
        p.pattern = "warm"
        p.reset_anchor = 7.5
        v["reset_fall_ns"] = {str(i): [3.0, 0.08] for i in [*range(32, 40), 41]}
        text = data_edges(body, p, v)
        # Four byte bits fall late. VALID and the other four stay on time.
        starts = re.findall(r"Vshape drive 0 PWL\(0 1 ([\d.]+)n", text)
        np.testing.assert_allclose(
            [float(t) for t in starts],
            [12.05, 10.45, 10.45, 10.45, 12.05, 12.05, 12.05, 10.45, 10.45],
        )
        p.skew = 0
        text = data_edges(body, p, v)
        self.assertEqual(text.count("Vshape drive 0 PWL(0 1 10.45n"), 9)
        self.assertEqual(text.count("Edata a gcore vcore gcore 0"), 2)
        p.pattern = "release"
        text = data_edges(body, p, v)
        self.assertEqual(text.count("Edata a gcore vcore gcore 0"), 11)


if __name__ == "__main__":
    unittest.main()
