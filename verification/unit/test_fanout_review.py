"""Only characterized, physically present protection loads explain fanout excess."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"))
import fanout_review as review


class FanoutReviewTests(unittest.TestCase):
    def test_report_rows_and_empty_case(self):
        self.assertEqual(review.flags("max slew\npin 1 2 -1 (VIOLATED)\n"), {})
        self.assertTrue(review.summarize({}, {"corner": {}})["project_fanout_pass"])
        text = "max fanout\nPin Limit Fanout Slack\n----\nb/Y 9 10 (VIOLATED)\nd/Q 9 12 -3 (VIOLATED)"
        self.assertEqual(review.flags(text), {"b/Y": 10, "d/Q": 12})
        with self.assertRaises(ValueError):
            review.flags(text.replace("9 10", "8 10"))

    def test_actual_diodes_only_and_functional_excess(self):
        pins = {"b/Y": ("output", review.LIB + "__buff_2"),
                **{f"gate{i}/A": ("input", review.LIB + "__and2_2") for i in range(9)},
                "protect/DIODE": ("input", review.LIB + "__diode_2")}
        metrics = {"corner": {"b/Y": dict(setup_ns=1, hold_ns=.05, slew_ns={"margin": .1},
                                         cap_pf={"margin": .2})}}
        row = review.classify("b/Y", 10, pins)
        result = review.summarize({"b/Y": row}, metrics)
        self.assertFalse(result["project_fanout_pass"])
        self.assertEqual(result["above_nine_without_diodes"], [])
        pins["protect/DIODE"] = ("input", review.LIB + "__buff_2")
        with self.assertRaises(ValueError):
            review.classify("b/Y", 10, pins)
        pins["ANTENNA_012/A"] = pins.pop("protect/DIODE")
        row = review.classify("b/Y", 10, pins)
        self.assertEqual(review.summarize({"b/Y": row}, metrics)["above_nine_without_diodes"], ["b/Y"])

    def test_mux_missing_limit_is_separate_and_bounded(self):
        pins = {"m/Y": ("output", review.LIB + "__mux4_2"), "p/A": ("input", review.LIB + "__and2_2")}
        text = "max slew\nm/Y 1.5 .91 .59 (MET)\np/A 1.5 .93 .57 (MET)"
        net = "Total capacitance: 0.240-0.290"
        check = review.electrical(text, "m/Y", pins, net, .493)
        self.assertNotIn("cap_pf", check)
        self.assertEqual(check["table_load_pf"]["actual"], .290)
        for limit in (None, .28):
            with self.assertRaises(ValueError):
                review.electrical(text, "m/Y", pins, net, limit)
        with self.assertRaises(ValueError):
            review.electrical(text.split("p/A")[0], "m/Y", pins, net, .493)
        with self.assertRaises(ValueError):
            review.electrical(text.replace("(MET)", "(VIOLATED)"), "m/Y", pins, net, .493)

    def test_clock_requires_launch_and_capture_checks_and_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "raw.rpt").write_text("max fanout\nb/Y 9 10 (VIOLATED)\n")
            (work / "annotation.rpt").write_text("Found 0 partially unannotated drivers.\n")
            pins = [f"PIN b/Y output {review.LIB}__clkbuff_4",
                    f"PIN d/DIODE input {review.LIB}__diode_2",
                    *[f"PIN q{i}/CLK input {review.LIB}__dfxtp_2" for i in range(9)]]
            text = "NET b/Y clk\n" + "\n".join(pins) + "\nPATH -from max 4\nPATH -from min .2\n"
            (work / "loads.txt").write_text(text)
            with self.assertRaisesRegex(ValueError, "timing coverage"):
                review.read_corner(work, {"b/Y": 10}, None)
            (work / "loads.txt").write_text(text + "PATH -to min .1\nPATH -to max 5\n")
            (work / "b.Y.net").write_text("Net clk\n")
            slew = "".join(f"{p.split()[1]} 1.5 .5 1 (MET)\n" for p in pins)
            (work / "b.Y.rpt").write_text("max slew\n" + slew + "max capacitance\nb/Y .9 .6 .3 (MET)\n")
            _, checks = review.read_corner(work, {"b/Y": 10}, None)
            self.assertEqual(checks["b/Y"]["hold_ns"], .1)
            (work / "annotation.rpt").write_text(" b/Y\nFound 0 partially unannotated drivers.\n")
            with self.assertRaisesRegex(ValueError, "extraction"):
                review.read_corner(work, {"b/Y": 10}, None)


if __name__ == "__main__":
    unittest.main()
