"""Analytical checks of the sheet element and finite mated ground contacts."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_feeds import ground_matrix
from socket_planes import CONTACTS, copper_layers, ground_paths, sha, sheet_matrix, validate_geometry

BOARDS = Path(__file__).resolve().parents[3]


class SocketPlanes(unittest.TestCase):
    def test_locked_multi_ply_and_unlocked_core(self):
        text = """
        (stackup
            (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
            (layer "F.Cu" (type "copper") (thickness 0.035))
            (layer "dielectric 1" (type "prepreg") (thickness 0.12 locked)
                (material "FR4 (woven)") addsublayer (thickness 0.15 locked))
            (layer "In1.Cu" (type "copper") (thickness 0.015))
            (layer "dielectric 2" (type "core") (thickness 0.38))
            (layer "B.Cu" (type "copper") (thickness 0.035)))
        (layer "unrelated" (type "copper") (thickness 42))
        """
        layers = copper_layers(text)
        self.assertEqual([r["name"] for r in layers], ["F.Cu", "In1.Cu", "B.Cu"])
        np.testing.assert_allclose([r["z"] for r in layers], [0.0175, 0.3125, 0.7175])
        for invalid in ("", "(thickness 0 locked)", "(thickness nan)", "(thickness 2 unsupported)"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                copper_layers(text.replace("(thickness 0.15 locked)", invalid))
        with self.assertRaises(ValueError):
            copper_layers(text.replace('(layer "dielectric 2" (type "core") (thickness 0.38))', ""))

    def test_real_boards_and_stale_geometry(self):
        for folder, count, span in (("motherboard", 4, 1.5292), ("ecp5-module", 8, 1.5386)):
            board, = (BOARDS / folder).glob("*.kicad_pcb")
            layers = copper_layers(board.read_text())
            self.assertEqual(len(layers), count)
            self.assertAlmostEqual(layers[-1]["z"] - layers[0]["z"], span)
            data = {"board": board, "board_sha256": sha(board), "layers": layers}
            validate_geometry(data)
            layers[-1]["z"] = 0.0829
            with self.assertRaisesRegex(ValueError, "Stale stackup"):
                validate_geometry(data)

    def test_three_feed_ground_matrix(self):
        carrier = {
            "taps": ["U11.8", "R201.2", *[f"J1.{i}" for i in CONTACTS]],
            "resistance_ohm": np.diag([0.1, 0.002] + [0.01] * 6),
        }
        module = {
            "taps": ["U102.72", "U102.19", "U102.42", *[f"U101.{i}" for i in CONTACTS]],
            "resistance_ohm": np.diag([0.007, 0.008, 0.009] + [0.01] * 6),
        }
        expected = np.diag([0.007, 0.008, 0.009]) + 0.11 / 6
        np.testing.assert_allclose(ground_matrix(carrier, module), expected)

    def test_rectangular_sheet(self):
        points = np.array([[0.0, 0.0], [4.0, 0.0], [4.0, 1.0], [0.0, 1.0]])
        triangles = np.array([[0, 1, 2], [0, 2, 3]])
        for elements in (triangles, triangles[:, ::-1]):
            matrix = sheet_matrix(points, elements, conductance=3).tocsr()
            current = matrix @ np.array([0.0, 1.0, 1.0, 0.0])
            self.assertAlmostEqual(current[1] + current[2], 3 / 4)
            self.assertAlmostEqual(sum(current), 0.0)

    def test_six_returns_and_remote_feedback(self):
        # Each contact has a 10 mΩ branch on each board and a 90 mΩ mating contact.
        # Bond land has a 7 mΩ branch. At zero feedback current its 2 mΩ branch drops zero.
        carrier_taps = [
            "U11.8",
            "C201.2",
            "J3.A1",
            "R201.2",
            *[f"J1.{i}" for i in CONTACTS],
        ]
        module_taps = ["U102.72", *[f"U101.{i}" for i in CONTACTS]]
        carrier = {
            "net": "GND",
            "taps": carrier_taps,
            "resistance_ohm": np.diag([0.123, 0.05, 0.9, 0.002] + [0.01] * 6),
        }
        module = {
            "net": "GND",
            "taps": module_taps,
            "resistance_ohm": np.diag([0.007] + [0.01] * 6),
        }
        rows = ground_paths(carrier, module, "U102.72", "U101")
        self.assertEqual(len(rows), 21)
        for row in rows:
            currents = row["current_fraction"].values()
            self.assertAlmostEqual(
                row["total_ground_to_feedback_ohm"], 0.007 + 0.11 / len(currents)
            )
            for current in currents:
                self.assertAlmostEqual(current, 1 / len(currents))


if __name__ == "__main__":
    unittest.main()
