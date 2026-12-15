"""Clock pulses and window energy for the powered 25 MHz overlap test."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"))

from implement import routed_layout
from power_grid import power_activity, power_edges


def fixture(pulses):
    header = ""
    for name, pins in {
        "clk_pad": {"Y": "r"},
        "gate": {"A": "e", "B": "r", "Y": "g"},
        "leaf": {"A": "g", "Y": "c"},
        "ff": {"CLK": "c", "Q": "q"},
    }.items():
        header += f"$scope module {name} $end\n"
        header += "".join(f"$var wire 1 {code} {pin} $end\n" for pin, code in pins.items())
        header += "$upscope $end\n"
    data = "#0\n$dumpvars\n1r\n0g\n0c\n0q\n$end\n"
    for i in range(5):
        data += f"#{40000*i+2000}\n0r\n"
        if i-1 in pulses:
            data += "0g\n0c\n"
        data += f"#{40000*i+19000}\n1r\n"
        if i in pulses:
            data += "1g\n1c\n"
    return header + data + "#200000\n"


class PhaseGatePowerTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.vcd = Path(work.name) / "window.vcd"

    def test_selected_layout_supersedes_first_repair(self):
        build = self.vcd.parent
        (build / "eco-final").mkdir()
        self.assertEqual(routed_layout(build), build / "eco-final")
        (build / "candidate").mkdir()
        self.assertEqual(routed_layout(build), build / "candidate")

    def test_reset_power_copy_leaves_signoff_untouched(self):
        layout = self.vcd.parent
        source = layout / "chip_top.sdc"
        text = "set_false_path" + chr(92) + "\n    -from [get_ports {rst_n_PAD}]\n"
        source.write_text(text)
        stimulus = power_edges.stimulus_sdc(layout, layout)
        self.assertEqual(source.read_text(), text)
        self.assertIn("-clock_fall 0 [get_ports rst_n_PAD]", stimulus.read_text())
        for unexpected in ("", text * 2):
            source.write_text(unexpected)
            with self.assertRaisesRegex(ValueError, "one reset exception"):
                power_edges.stimulus_sdc(layout, layout)

    def test_macro_controls_sampled_before_clock(self):
        header = "".join(
            f"$scope module chip.banks[{bank}].lanes[{lane}].mem $end\n"
            f"$var wire 1 c CLK $end\n$var wire 1 e{bank} CEN $end\n"
            f"$var wire 1 w{bank} GWEN $end\n$upscope $end\n"
            for bank in range(4) for lane in range(4))
        init = "#0\n$dumpvars\n0c\n0e0\n0w0\n1e1\n1w1\n1e2\n1e3\n$end\n"
        data = "#2\n1c\n1e0\n0e1\n#3\n0c\n#4\n1c\n1e1\n"
        data += "".join(f"#{t}\n0c\n#{t+1}\n1c\n" for t in (5, 7, 9))
        self.vcd.write_text(header + init + data)
        self.assertEqual(power_activity.sram_commands(self.vcd), [(0, "write"), (1, "read")] + [(None, "idle")] * 3)
        self.vcd.write_text(header + init.replace("1e1", "0e1") + data)
        with self.assertRaisesRegex(ValueError, "Multiple banks"):
            power_activity.sram_commands(self.vcd)

        pair = init.replace("0w0", "1w0").replace("1e2", "0e2\n1w2")
        self.vcd.write_text(header + pair + data.replace("1e0", "1e0\n1e2"))
        with self.assertRaisesRegex(ValueError, "Multiple banks"):
            power_activity.sram_commands(self.vcd)
        self.assertEqual(power_activity.sram_commands(self.vcd, dual_reads=True)[0], ([0, 2], "read"))
        for invalid in ([(0, "read"), (2, "write")], [(1, "read"), (3, "read")],
                        [(0, "read"), (1, "read"), (2, "read")]):
            with self.assertRaisesRegex(ValueError, "Multiple banks"):
                power_activity.sram_cycle(invalid, dual_reads=True)

    def test_simultaneous_reads_use_distinct_macro_clocks(self):
        import numpy as np
        import transient_ir_check as ir

        def wave(profile, ts, skew, op):
            return ts + skew + {"idle": 0, "read": 10, "write": 20}[op]

        commands = [([0, 2], "read"), ([1, 2], "read"), (3, "write"), (None, "idle"), (0, "read")]
        timing = {"banks": [{"min_ns": i} for i in range(4)]}
        with patch.object(ir, "sram_current", wave):
            samples = ir.recorded_currents(commands, timing, "test", "min_ns", np.array([0., .5]))
            with self.assertRaisesRegex(ValueError, "Unexpected SRAM"):
                ir.recorded_currents([([0, 2], "write")] * 5, timing, "test", "min_ns", np.array([0.]))
        expected = np.array([[10, 1, 12, 3], [0, 11, 12, 3], [0, 1, 2, 23], [0, 1, 2, 3], [10, 1, 2, 3]])
        np.testing.assert_array_equal(samples[::2], expected.repeat(4, axis=1))
        np.testing.assert_array_equal(samples[1::2], expected.repeat(4, axis=1) + .5)

    def test_generated_delay_instances_conserve_nonclock_power(self):
        cell = "core.return_bit[5].delayed.stage[3].return_delay_cell"
        escaped = cell.replace("[", r"\[").replace("]", r"\]")
        self.vcd.write_text(
            f"$scope module {cell} $end\n$var wire 1 d Y $end\n$upscope $end\n"
            "$scope module ff $end\n$var wire 1 q Q $end\n$upscope $end\n"
            "#0\n$dumpvars\n0d\n0q\n$end\n#20000\n1q\n1d\n#60000\n0q\n0d\n")
        report = self.vcd.with_suffix(".rpt")
        report.write_text(f"header\nheader\nheader\n0 0 0 0.0002 {escaped}\n0 0 0 0.0008 ff\n")
        times = {(cell + "/Y", "link ^", b"1"): 4., (cell + "/Y", "link ^", b"0"): 4.25,
                 ("ff/Q", "link ^", b"1"): 3., ("ff/Q", "link ^", b"0"): 3.}
        bins = power_edges._histogram(self.vcd, report, times, 3., 1., set())
        self.assertEqual(bins, [[0., .8], [1., .1], [1.25, .1]])
        shifted = self.vcd.read_bytes().replace(b"#20000", b"#12000").replace(b"#60000", b"#52000")
        self.vcd.write_bytes(power_activity.WINDOW_TAG + shifted)
        self.assertEqual(power_edges._histogram(self.vcd, report, times, 3., 1., set()), bins)
        per_cycle = power_edges._histogram(self.vcd, report, times, 3., 1., set(), by_cycle=True)
        self.assertEqual(per_cycle, [[(0, 0.), .4], [(0, 1.), .1], [(1, 0.), .4], [(1, 1.25), .1]])
        self.assertAlmostEqual(sum(weight for _, weight in per_cycle), 1.)
        for delay, weight in bins:
            self.assertAlmostEqual(sum(w for (_, t), w in per_cycle if t == delay), weight)
        with self.assertRaisesRegex(ValueError, "non-clock logic"):
            power_edges._histogram(self.vcd, report, times, 3., 1.002, set())

    def test_replay_uses_the_actual_closing_fall(self):
        # The first raw fall belongs to the previous cycle. The final
        # selected pulse closes two ns into the next raw capture period.
        chip = "$scope module chip $end\n$var wire 1 q data $end\n$upscope $end\n"
        for pulses, pattern in [({4}, [0, 0, 0, 0, 1]), ({-1}, [0] * 5)]:
            raw = fixture(pulses).replace("#19000\n", "#19000\n1q\n")
            if -1 in pulses:
                raw = raw.replace("0g\n0c\n0q", "1g\n1c\n0q")
            full = chip + raw + "#202000\n0r\n" + ("0g\n0c\n" if 4 in pulses else "") + "#219000\n1r\n#240000\n"
            self.vcd.write_text(raw)
            with self.assertRaisesRegex(ValueError, "Nonperiodic legacy"):
                power_activity.measure_clocks(self.vcd)
            power_activity.high_activity(full.encode(), self.vcd.parent, 6, 0)
            window = self.vcd.parent / "high-activity.vcd"
            self.assertEqual(power_activity.measure_clocks(window)["enable"]["gate"], [pattern, pattern])
            with self.assertRaisesRegex(ValueError, "outside"):
                power_activity.high_activity(full.encode(), self.vcd.parent, 6, 1)
            if 4 in pulses:
                self.assertIn("#194000\n0r\n0g\n0c", window.read_text())
                window.write_text(window.read_text().replace("0r\n0g\n0c", "0r"))
                with self.assertRaisesRegex(ValueError, "Incomplete gated pulse"):
                    power_activity.measure_clocks(window)

    def test_burst_with_one_enabled_cycle(self):
        self.vcd.write_text(fixture({2}))
        trace = power_activity.measure_clocks(self.vcd)
        self.assertEqual(trace["registers"], {"ff": "gate"})
        self.assertEqual(trace["enable"]["gate"], [[0, 0, 1, 0, 0]] * 2)
        self.assertEqual(trace["enable"]["link"], [[1] * 5] * 2)
        # Already duty-weighted OpenSTA totals must be recovered exactly.
        report = self.vcd.with_suffix(".rpt")
        report.write_text("title\nunits\n---\n0 0 0 .0002 gate\n0 0 0 .0004 leaf\n")
        arrivals = {(name + "/Y", phase, level): delay for name in ("gate", "leaf")
                    for phase, level, delay in (("link ^", b"1", 3.), ("link v", b"0", 26.),
                                                ("link v", b"1", 28.))}
        result = power_edges.clock_histogram(report, arrivals, 3., .6, trace)
        self.assertAlmostEqual(sum(row[3] for row in result["domain_bins_mw"]), 3.)
        self.assertAlmostEqual(result["mw"], .6)

    def test_no_pulses_and_disconnected_branch(self):
        self.vcd.write_text(fixture(set()))
        trace = power_activity.measure_clocks(self.vcd)
        self.assertEqual(trace["enable"]["gate"], [[0] * 5] * 2)
        self.vcd.write_text(fixture({1}).replace("1g\n1c", "1g"))
        with self.assertRaisesRegex(ValueError, "branches disagree"):
            power_activity.measure_clocks(self.vcd)

    def test_force_control_follows_physical_clock_not_pin_order(self):
        netlist = """gf180mcu_ocd_io__in_s clk_pad (.Y(net1));
                     gf180mcu_as_sc_mcu7t3v3__clkbuff_8 root (.A(net1), .Y(net2));
                     gf180mcu_as_sc_mcu7t3v3__and2_2 g0 (.A(net2), .B(en0), .Y(fp));
                     gf180mcu_as_sc_mcu7t3v3__and2_4 g1 (.A(en1), .B(net2), .Y(mac));
                     gf180mcu_as_sc_mcu7t3v3__and2_2 g2 (.B(en2), .A(net2), .Y(meta));"""
        self.assertEqual(power_activity.gate_enables(netlist), {"g0": "B", "g1": "A", "g2": "B"})
        pair = netlist + """
                     gf180mcu_as_sc_mcu7t3v3__and2_2 g3 (.A(net2), .B(u.engine.run_pair ), .Y(pair));"""
        self.assertEqual(power_activity.gate_enables(pair)["g3"], "B")
        snapshot = pair + """
                     gf180mcu_as_sc_mcu7t3v3__and2_2 g4 (.A(u.engine.run_snapshot ), .B(net2), .Y(snapshot));"""
        self.assertEqual(power_activity.gate_enables(snapshot)["g4"], "A")
        gated = snapshot + "".join(
            f"\ngf180mcu_as_sc_mcu7t3v3__and2_2 a{i} (.A(net2), .B(u.engine.scale.run_acc[{i}] ), .Y(acc{i}));"
            for i in range(8)
        )
        self.assertEqual(len(power_activity.gate_enables(gated)), 13)
        self.assertIn("acc7", power_activity.gated_phases(gated))
        with self.assertRaisesRegex(ValueError, "eight accumulator gates"):
            power_activity.gate_enables(gated.replace("run_acc[7]", "other"))
        self.assertEqual(power_activity.gated_phases(snapshot), {"mac", "meta", "fp", "pair", "snapshot"})
        with self.assertRaisesRegex(ValueError, "Expected gate count"):
            power_activity.gate_enables(snapshot.replace("net2), .Y(snapshot)", "other), .Y(snapshot)"))
        with self.assertRaisesRegex(ValueError, "requires paired"):
            power_activity.gate_enables(snapshot.replace("run_pair", "other"))
        with self.assertRaisesRegex(ValueError, "Expected gate count"):
            power_activity.gate_enables(netlist.replace("net2), .Y(meta)", "other), .Y(meta)"))
