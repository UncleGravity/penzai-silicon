"""Reject phase audits that lose physical clocks or skip the adverse shift."""

import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/kr260-host"))
import bench_review as review


class PhaseTimingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        config = {
            "sample_clock": "sample_unbuffered", "base_registers": 87,
            "sample_registers": 10, "CLKIN1_PERIOD": 10, "DIVCLK_DIVIDE": 1,
            "CLKFBOUT_MULT_F": 10, "CLKOUT0_DIVIDE_F": 10, "CLKOUT0_PHASE": 0,
            "CLKOUT0_DUTY_CYCLE": .5, "CLKOUT0_USE_FINE_PS": "TRUE",
            "CLKFBOUT_USE_FINE_PS": "FALSE",
            **{f"CLKOUT{i}_USE_FINE_PS": "FALSE" for i in range(1, 7)},
        }
        self.write_tsv("phase-config.tsv", [dict(property=k, value=v) for k, v in config.items()])
        self.names = [f"bridge/sampled_c2h_data_reg[{i}]" for i in range(8)] + [
            "bridge/sampled_h2c_ready_reg", "bridge/sampled_c2h_valid_reg"]
        self.write_tsv("sampler-cells.tsv", [dict(name=name, ref_name="FDCE",
            clock_pin=name + "/C", clock_net="bridge/sample_clk", is_c_inverted="1'b1")
            for name in self.names])
        self.data = {"return_ports_by_corner": [{"edge": "fall"}],
                     "forward_ports_by_corner": [{"edge": "rise"}],
                     "forwarded_clock_by_corner": [{"edge": "rise"}]}
        rows = []
        adverse = {("early", "controls", "max"), ("early", "internal", "min"),
                   ("late", "internal", "max"), ("late", "controls", "min")}
        for phase, shift in {"native": 0, "nominal": 0, "early": -2, "late": 2}.items():
            for kind in ("internal", "controls"):
                for delay in ("max", "min"):
                    penalty = 2 if (phase, kind, delay) in adverse else 0
                    rows.append(dict(phase=phase, shift_ns=shift, kind=kind, delay=delay,
                                     extra_uncertainty_ns=penalty, slack_ns=4 - penalty, path_count=1))
                    self.path(phase, kind, delay).write_text(self.path_text(phase, kind, delay, penalty))
        self.write_tsv("phase-timing.tsv", rows)

    def write_tsv(self, name, rows):
        with (self.directory / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)

    def path(self, phase="nominal", kind="controls", delay="max"):
        return self.directory / f"phase-{phase}-{kind}-{delay}.rpt"

    def path_text(self, phase, kind, delay, penalty):
        internal, maximum = kind == "internal", delay == "max"
        source = self.names[0] + "/C" if internal else "bridge/phase_reg[0]/C"
        destination = "bridge/rx_data_reg[0]/D" if internal else self.names[0] + "/CE"
        capture, launch = (("clk_pl_0 rise", "sample_unbuffered fall") if internal else
                           ("sample_unbuffered fall", "clk_pl_0 rise"))
        capture_time, launch_time = ((10, 5) if maximum else (0, 5)) if internal else (
            (5, 0) if maximum else (5, 10))
        user = "" if phase == "native" else f"    User Uncertainty (UU): {penalty:.3f}ns\n"
        suffix = "" if phase == "native" else " + UU"
        return f"""Slack (MET) : {4-penalty:.3f}ns
  Source: {source}
  Destination: {destination}
  Path Type: {'Setup (Max' if maximum else 'Hold (Min'} at Slow Process Corner)
  Requirement: {capture_time-launch_time:.3f}ns ({capture}@{capture_time:.3f}ns - {launch}@{launch_time:.3f}ns)
  Clock Uncertainty: {0.180+penalty:.3f}ns jitter + PE{suffix}
    Discrete Jitter (DJ): 0.147ns
    Phase Error (PE): 0.099ns
{user}  PS8 ps/inst/PS8_i/PLCLK[0]
  MMCM MMCME4_ADV (Prop_MMCM_CLKIN1_CLKOUT0)
  native routed clock delay 2.930ns
  PS8 ps/inst/PS8_i/PLCLK[0]
"""

    def calculate(self):
        return review.sampler(self.directory, self.data)

    def test_native_clocks_and_adverse_phase_penalties_pass(self):
        sampling, evidence = self.calculate()
        self.assertIsNone(sampling["external_phase_guard_ns"])
        self.assertFalse(sampling["external_phase_measured"])
        self.assertEqual(sampling["nominal_programmed_range_ns"], [3, 7])
        self.assertTrue(evidence["native_and_zero_phase_paths_identical"])
        self.assertEqual(len(evidence["reports"]), 16)

    def test_lost_inherited_clock_path_is_rejected(self):
        path = self.path("early")
        original = path.read_text()
        for changed in (original.replace("ps/inst/PS8_i/PLCLK[0]", "missing", 1),
                        original.replace("MMCME4_ADV (Prop_MMCM_CLKIN1_CLKOUT0)", "missing"),
                        original + "clock source latency 0.000\n"):
            path.write_text(changed)
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "native master/MMCM"):
                self.calculate()

    def test_same_slack_with_changed_zero_phase_clock_path_is_rejected(self):
        path = self.path()
        path.write_text(path.read_text().replace("2.930ns", "1.731ns"))
        with self.assertRaisesRegex(ValueError, "untouched routed timing"):
            self.calculate()

    def test_wrong_or_missing_phase_penalty_is_rejected(self):
        path = self.path("early")
        path.write_text(path.read_text().replace("User Uncertainty (UU): 2.000ns", "User Uncertainty (UU): 0.000ns"))
        with self.assertRaisesRegex(ValueError, "wrong phase penalty"):
            self.calculate()

    def test_incomplete_phase_matrix_is_rejected(self):
        path = self.directory / "phase-timing.tsv"
        path.write_text("\n".join(path.read_text().splitlines()[:-1]) + "\n")
        with self.assertRaisesRegex(ValueError, "Incomplete phase"):
            self.calculate()


if __name__ == "__main__":
    unittest.main()
