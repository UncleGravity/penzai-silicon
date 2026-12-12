"""Closed-form checks for the sheet, via barrel and contact terms."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from socket_copper import RAILS, solve_rail


def rectangle(left, right):
    return [[left, 0], [right, 0], [right, 1], [left, 1]]


class SocketCopper(unittest.TestCase):
    def test_four_square_strip(self):
        geometry = {
            'outer_copper_mm': .035,
            'rails': {RAILS[0]: {'vias': [], 'shapes': [
                [0, None, rectangle(0, 4.125)],
                [0, 'L200.2', rectangle(0, .0625)],
                [0, 'R200.1', rectangle(0, .0625)],
                [0, 'U12.5', rectangle(4.0625, 4.125)],
            ]}},
        }
        for pitch in (.0625, .03125):
            result = solve_rail(geometry, RAILS[0], pitch, 20, 1, None)
            self.assertAlmostEqual(result['feedback_tap_to_breaker_mV'], 1000*4*1.724e-8/35e-6, places=7)

    def test_one_barrel_and_one_contact_in_series(self):
        geometry = {
            'outer_copper_mm': .035, 'board_thickness_mm': 1.6,
            'rails': {RAILS[1]: {'vias': [[.5, .5, .30]], 'shapes': [
                [0, 'U12.6', rectangle(0, 1)], [1, 'J1.9', rectangle(0, 1)],
            ]}},
        }
        barrel_area = math.pi * ((.17e-3)**2 - (.15e-3)**2)
        ohms = .090 + 1.724e-8 * .0016 / barrel_area
        result = solve_rail(geometry, RAILS[1], .05, 20, .1, 'J1.9')
        self.assertAlmostEqual(result['breaker_land_to_mated_positive_mV'], 1000*.1*ohms, places=8)
        self.assertAlmostEqual(result['supply_contacts_A']['J1.9'], .1, places=9)


if __name__ == '__main__':
    unittest.main()
