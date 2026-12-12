"""Self-contained checks for the verified host falling-edge capture boundary."""

import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/kr260-host"))
import kr260_review as review


class ReturnSamplerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.names = [f"bridge/sampled_c2h_data_reg[{i}]" for i in range(8)] + [
            "bridge/sampled_c2h_valid_reg", "bridge/sampled_h2c_ready_reg"]
        self.cells = [dict(name=name, ref_name="FDCE", clock_pin=name + "/C",
                           clock_net="bridge/clk", is_c_inverted="1'b1") for name in self.names]
        self.write_cells()
        self.data = review.datasheet(self.datasheet())
        for kind in ("internal", "controls"):
            for delay in ("max", "min"):
                self.report(kind, delay).write_text(self.path_text(kind, delay))

    def write_cells(self):
        with (self.directory / "sampler-cells.tsv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.cells[0]), delimiter="\t")
            writer.writeheader()
            writer.writerows(self.cells)

    @staticmethod
    def datasheet():
        def rows(ports, edge):
            return "\n".join(f"clk_pl_0 | {port} | unused | unused | 1.0 ({edge}) | {corner} | "
                             f"0.1 ({edge}) | {corner} | unused"
                             for port in sorted(ports) for corner in ("FAST", "SLOW"))
        return ("Input Ports Setup/Hold\n" + rows(review.RETURNS, "f") +
                "\nOutput Ports Clock-to-out\n" + rows(review.FORWARD | {"link_clk"}, "r") +
                "\nSetup between Clocks\n")

    def report(self, kind="internal", delay="max"):
        return self.directory / f"sampler-{kind}-{delay}.rpt"

    def path_text(self, kind, delay):
        internal, maximum = kind == "internal", delay == "max"
        source = self.names[0] + "/C" if internal else "bridge/armed_reg/C"
        destination = "bridge/rx_data_reg[0]/D" if internal else self.names[0] + "/CLR"
        capture_edge, launch_edge = ("rise", "fall") if internal else ("fall", "rise")
        capture_time, launch_time = ((10, 5) if maximum else (0, 5)) if internal else (
            (5, 0) if maximum else (5, 10))
        check = ("Setup" if maximum else "Hold") if internal else ("Recovery" if maximum else "Removal")
        return f"""Slack (MET) : 0.250ns
  Source: {source}
  Destination: {destination}
  Path Type: {check} ({'Max' if maximum else 'Min'} at Slow Process Corner)
  Requirement: {capture_time-launch_time:.3f}ns (clk_pl_0 {capture_edge}@{capture_time:.3f}ns - clk_pl_0 {launch_edge}@{launch_time:.3f}ns)
  Duty Cycle Distortion (DCD): 0.200ns
"""

    def calculate(self):
        return review.return_sampler(self.directory, self.data)

    def test_exact_ten_samplers_accept_vivado_boolean_spellings(self):
        for spelling in ("1'b1", "1", "TRUE"):
            for cell in self.cells:
                cell["is_c_inverted"] = spelling
            self.write_cells()
            sampling, evidence = self.calculate()
            self.assertEqual(sampling, dict(sample_offset_ns=5.0, external_phase_guard_ns=.2,
                capture_edge="fall", forwarded_clock_edge="rise", ports=sorted(review.RETURNS), verified=True))
            self.assertEqual(len(evidence["cells"]), 10)
            self.assertEqual(len(evidence["reports"]), 4)
            self.assertTrue(all(row["worst_slack_ns"] == .25 for row in evidence["reports"].values()))

    def test_missing_duplicate_and_noninverted_cells_are_rejected(self):
        original = [dict(cell) for cell in self.cells]
        variants = [original[:-1], original[:-1] + [dict(original[0])],
                    [dict(original[0], is_c_inverted="1'b0")] + original[1:]]
        for cells in variants:
            self.cells = cells
            self.write_cells()
            with self.subTest(cells=cells), self.assertRaises(ValueError):
                self.calculate()

    def test_wrong_return_or_forward_edge_is_rejected(self):
        for key in ("return_ports_by_corner", "forward_ports_by_corner", "forwarded_clock_by_corner"):
            old = self.data[key][0]["edge"]
            self.data[key][0]["edge"] = "rise" if old == "fall" else "fall"
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.calculate()
            self.data[key][0]["edge"] = old

    def test_same_edge_wrong_phase_or_inconsistent_requirement_is_rejected(self):
        path = self.report()
        original = path.read_text()
        variants = [original.replace("rise@10.000ns", "fall@10.000ns"),
                    original.replace("5.000ns (clk", "10.000ns (clk"),
                    original.replace("rise@10.000ns", "rise@15.000ns")]
        for text in variants:
            path.write_text(text)
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "half-cycle"):
                self.calculate()

    def test_negative_slack_and_wrong_analysis_are_rejected(self):
        path = self.report("controls", "min")
        original = path.read_text()
        for text in (original.replace("0.250ns", "-0.001ns"), original.replace("(Min", "(Max"),
                     original.replace("Slack (MET)", "Slack (VIOLATED)")):
            path.write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.calculate()

    def test_external_guard_covers_every_reported_duty_distortion(self):
        for kind in ("internal", "controls"):
            for delay in ("max", "min"):
                path = self.report(kind, delay)
                original = path.read_text()
                path.write_text(original.replace("0.200ns", "0.201ns"))
                with self.subTest(kind=kind, delay=delay), self.assertRaisesRegex(ValueError, "phase guard"):
                    self.calculate()
                path.write_text(original)

    def test_unrelated_register_or_empty_timing_report_is_rejected(self):
        path = self.report()
        original = path.read_text()
        for text in (original.replace(self.names[0], "bridge/unrelated_reg"), "No paths found.\n"):
            path.write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.calculate()

    def test_datasheet_requires_complete_same_edge_bounds(self):
        text = self.datasheet()
        self.assertEqual(len(self.data["return_ports_by_corner"]), 20)
        self.assertTrue(all(row["edge"] == "fall" for row in self.data["return_ports_by_corner"]))
        for changed in (text.replace("0.1 (f)", "0.1 (r)", 1),
                        text.replace("clk_pl_0 | c2h_data[0]", "clk_pl_0 | absent", 1)):
            with self.assertRaises(ValueError):
                review.datasheet(changed)


if __name__ == "__main__":
    unittest.main()
