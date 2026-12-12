"""Validate the three-feed package and command replay without OpenROAD or a PDK."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "targets/gf180-asic/profile2-fp32"))
import bond_geometry
import transient_ir_check as ir


class CoreSupply(unittest.TestCase):
    def test_hot_wire_includes_both_segments(self):
        bonds = {
            "projected_spans_mm": [1.0, 2.0],
            "assumed_apex_above_pcb_mm": 0.4,
            "assumed_apex_fraction_from_finger": 0.3,
            "die_top_above_pcb_mm": 0.4,
            "diameter_um": 20.0,
        }
        expected_mm = [0.5 + 0.7, np.hypot(0.6, 0.4) + 1.4]
        rho = 1.724e-5 * (1 + 0.00393 * 65)
        hot = bond_geometry.copper_resistance(bonds, 85)
        np.testing.assert_allclose(hot, np.asarray(expected_mm) * rho / (np.pi * 0.01**2))
        bonds["diameter_um"] = 40.0
        np.testing.assert_allclose(bond_geometry.copper_resistance(bonds, 85), hot / 4)

    def test_board_and_cob_hash_guards(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            data = json.loads(ir.BOARD_JSON.read_text())
            path, board = tmp / "model.json", tmp / "board"
            board.write_text("wrong board")
            with patch.object(ir, "BOARD_JSON", path), patch.object(ir, "CARRIER", board), \
                    patch.object(bond_geometry, "BOARD", board):
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Stale carrier"):
                    ir.board_model()
                data["board_sha256"]["carrier"] = hashlib.sha256(board.read_bytes()).hexdigest()
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Stale cob"):
                    ir.board_model()

    def test_mixed_commands_and_bank_specific_idle_skew(self):
        timing = {"banks": [{"min_ns": j, "max_ns": j + 4} for j in range(4)]}
        commands = [(2, "read"), (0, "write"), (1, "read"), (None, "idle"), (3, "write")]

        def fake(profile, times, skew, op):
            return np.full(len(times), skew + {"idle": 0, "read": 10, "write": 20}[op])

        with patch.object(ir, "sram_current", fake):
            for bound, offset in (("min_ns", 0), ("max_ns", 4)):
                result = ir.recorded_currents(commands, timing, "test", bound, [0, 1])
                expected = np.tile(np.arange(4) + offset, (5, 1))
                expected[0, 2] += 10
                expected[1, 0] += 20
                expected[2, 1] += 10
                expected[4, 3] += 20
                np.testing.assert_array_equal(result, expected.repeat(2, axis=0).repeat(4, axis=1))
            with self.assertRaises(ValueError):
                ir.recorded_currents(commands[:-1], timing, "test", "min_ns", [0, 1])
            with self.assertRaises(ValueError):
                ir.recorded_currents([(4, "read")] * 5, timing, "test", "min_ns", [0, 1])


if __name__ == "__main__":
    unittest.main()
