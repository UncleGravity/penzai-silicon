# SPDX-License-Identifier: Apache-2.0
"""Small countable panels, independent of the optional model data."""

import unittest

import numpy as np
from bounds import estimate


class PanelTest(unittest.TestCase):
    def test_three_rows_one_panel(self):
        # Three K32 rows each consume eight X words. Each Q2 panel is 32 words.
        layer = [(2, np.ones((3, 32), np.int8), np.ones((16, 32), np.int8))]
        for rows, cols, mode, reads, clocks in (
            (1, 16, "plain", 3 * 32 + 24, 3 * 33),
            (1, 16, "alternate", 2 * 32 + 24, 3 * 33),
            (2, 8, "plain", 4 * 32 + 48, 4 * 33),
            (2, 8, "replay", 2 * 32 + 24, 4 * 33),
            (2, 16, "alternate", 32 + 24, 2 * 33),
            (4, 8, "replay", 32 + 24, 2 * 33),
        ):
            with self.subTest(rows=rows, cols=cols, mode=mode):
                b = estimate(layer, rows, cols, mode)
                self.assertEqual((b["grants"], b["booth"]), (reads, clocks))

    def test_zero_skip_and_minimum_int4(self):
        x = np.zeros((2, 32), np.int8)
        x[0, :2] = 1
        x[1, 0] = 1
        w = np.ones((16, 32), np.int8)
        w[8, 1:3] = -8  # One active exception in the second half.
        b = estimate([(4, x, w)], 2, 8, "replay")
        self.assertEqual((b["weight_reads"], b["x_reads"]), (64, 16))
        self.assertEqual((b["booth"], b["magnitude"], b["serial"]), (70, 75, 78))
        b = estimate([(4, x, w)], 1, 16, "alternate")
        self.assertEqual((b["booth"], b["magnitude"], b["serial"]), (69, 73, 75))

    def test_one_position(self):
        layer = [(2, np.ones((1, 32), np.int8), np.ones((16, 32), np.int8))]
        plain = estimate(layer, 1, 16, "plain")
        alt = estimate(layer, 1, 16, "alternate")
        for key in ("weight_reads", "x_reads", "booth"):
            self.assertEqual(plain[key], alt[key])


if __name__ == "__main__":
    unittest.main()
