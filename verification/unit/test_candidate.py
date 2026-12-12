"""Guard against incomplete or non-numeric timing receipts."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from verification.system.candidate import (
    CORNERS,
    ROOT,
    check_inputs,
    margins,
    replay_path,
    return_review,
    sha,
)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"corner": corner, "setup_slack_ns": 5.0, "hold_slack_ns": 0.01}
            for corner in CORNERS
        ]

    def test_minimum_keeps_sign(self):
        self.rows[1]["hold_slack_ns"] = -0.0001
        self.assertEqual(margins({"corners": self.rows})["hold_slack_ns"], -0.0001)

    def test_duplicate_or_incomplete(self):
        for rows in (self.rows[:-1], self.rows[:-1] + [self.rows[0]]):
            with self.assertRaises(ValueError):
                margins({"corners": rows})

    def test_not_a_number(self):
        self.rows[0]["setup_slack_ns"] = float("nan")
        with self.assertRaises(ValueError):
            margins({"corners": self.rows})

    def test_conditional_setup_needs_evidence(self):
        return_review({"raw_all_paths_passed": True}, Path("."))
        channel = {
            "raw_all_paths_passed": False,
            "controlled_release": {
                "passed": True,
                "diagnostic_failures": 1,
                "bits": [4],
                "minimum_settling_ns": 38.0,
            },
            "inputs": {},
        }
        with self.assertRaisesRegex(ValueError, "Missing evidence inputs"):
            return_review(channel, Path("."))
        for k, v in (("bits", [1]), ("bits", [7]), ("minimum_settling_ns", -0.001), ("passed", False)):
            bad = dict(channel, controlled_release={**channel["controlled_release"], k: v})
            with self.assertRaisesRegex(ValueError, "Unqualified"):
                return_review(bad, Path("."))

    def test_wrong_or_stale_physical_input(self):
        with TemporaryDirectory() as folder:
            view = Path(folder) / "chip_top.odb"
            view.write_bytes(b"one")
            hashes = {str(view): sha(view)}
            check_inputs(hashes, [view])
            with self.assertRaises(ValueError):
                check_inputs(hashes, [view.with_suffix(".gds")])
            view.write_bytes(b"two")
            with self.assertRaises(ValueError):
                check_inputs(hashes, [view])

    def test_archived_input_paths_and_hashes(self):
        with TemporaryDirectory() as folder:
            host = Path(folder)
            original = Path("/original/chip")

            def locate(path):
                return replay_path(path, original=original, penzai=host)

            fpga = original.parent / "penzai/fpga/build"
            self.assertEqual(locate(fpga / "../../../chip/hardware/a.sv"), ROOT / "hardware/a.sv")
            self.assertEqual(locate("/original/chip-other/file"), Path("/original/chip-other/file"))
            path = host / "driver.cpp"
            path.write_bytes(b"driver")
            hashes = {"/original/penzai/driver.cpp": sha(path)}
            check_inputs(hashes, [path], locate=locate)
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "File changed"):
                check_inputs(hashes, [path], locate=locate)
