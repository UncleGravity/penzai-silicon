"""The 5 ns transition limit belongs exclusively to the return side of the pads."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"))

from signoff import RETURN_PADS, return_slew_category, verify_return_limits


class ReturnSlew(unittest.TestCase):
    def test_only_external_pin_and_port_use_pad_limit(self):
        self.assertEqual(len(RETURN_PADS), 11)
        for pin in ("bidir[32].pad/PAD", "bidir_PAD[43]"):
            self.assertEqual(return_slew_category(pin, 1.5, 5.0, liberty_only=False), "external_above_core_target")
        for pin in ("bidir[32].pad/A", "bidir[32].pad/Y", "bidir[41].pad/OE",
                    "bidir[31].pad/PAD", "bidir_PAD[42]", "clk_pad/PAD", "logic/Q"):
            self.assertIsNone(return_slew_category(pin, 1.5, 2.0, liberty_only=False))

    def test_excess_slew_and_independent_violations_stay_blocking(self):
        for pin, kind in (("bidir[43].pad/PAD", "slew_pad_out"), ("bidir_PAD[32]", "slew_port_out")):
            self.assertEqual(return_slew_category(pin, 1.5, 5.001, liberty_only=False), kind)
            self.assertEqual(return_slew_category(pin, 1.0, 2.0, liberty_only=False), kind)
            self.assertEqual(return_slew_category(pin, 1.5, 2.0, liberty_only=True), kind)

    def test_missing_mismatched_or_stale_liberty_check_fails(self):
        report = "".join(f"{pin} 5.0000000 2.8 2.2 (MET)\n" for pin in RETURN_PADS.values())
        verify_return_limits(report)
        for bad in (report.split("\n", 1)[1], report.replace("[43]", "[42]"),
                    report.replace("5.0000000", "1.0000000", 1), report + report):
            with self.assertRaises(ValueError):
                verify_return_limits(bad)
