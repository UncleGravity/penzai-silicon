"""The retained cable correction must only cost timing margin on D17–19."""

import json
import unittest
from copy import deepcopy

from verification.boards.legacy.link.polling_timing import (
    ROOT,
    STUDY,
    apply,
    controlled_setup,
)
from verification.boards.legacy.link.rev3_sta import CORNERS, byte_launch, check_pulses


class PollingTimingTests(unittest.TestCase):
    def setUp(self):
        self.deltas = json.loads(STUDY.read_text())["rows"]
        self.rows = [
            {
                "name": c,
                "host": h,
                "edge": e,
                "sig": f"h2c_data[{i}]" if i < 32 else f"other{i}",
                "direction": "forward" if i < 34 else "returns",
                "setup": 10.0,
                "hold": 5.0,
            }
            for i in range(44)
            for e in ("rise", "fall")
            for c in range(9)
            for h in range(2)
        ]

    def test_reset_revision_keeps_the_original_ribbon_study_identifiable(self):
        key = "hardware/boards/motherboard/kr260-motherboard.kicad_pcb"
        record = json.loads((ROOT / "verification/electrical/package/sources.json").read_text())
        study = json.loads(STUDY.read_text())
        self.assertEqual(study["board"], record["checkout"][key])
        self.assertEqual(study["measured_board"], "0e124654b724751719a22fc919d0f347afa1cb84b9e433eb779f64b8f088d781")
        self.assertEqual(study["study_sha256"], "e56fe7741ae892e769c593fb5602fde898b38722a480217be16c2765316bc9b2")

    def test_reduces_only_target_paths(self):
        summary = apply(self.rows, self.deltas)
        self.assertEqual(summary["returns"], {"setup": 10.0, "hold": 5.0})
        self.assertEqual(sum(p["setup"] < 10.0 for p in self.rows), 108)
        self.assertTrue(all(p["hold"] <= 5.0 for p in self.rows))
        self.assertAlmostEqual(
            summary["forward"]["setup"],
            10.0 - max(d["worst_setup_delta_ns"] for d in self.deltas),
        )

    def test_duplicate_path(self):
        self.rows[-1] = self.rows[0]
        with self.assertRaises(ValueError):
            apply(self.rows, self.deltas)

    def test_missing_edge(self):
        with self.assertRaises(ValueError):
            apply(self.rows, self.deltas[:-1])

    def test_non_finite(self):
        self.deltas[1]["worst_hold_delta_ns"] = float("nan")
        with self.assertRaises(ValueError):
            apply(self.rows, self.deltas)


class ControlledReleaseTests(unittest.TestCase):
    def setUp(self):
        self.paths = {"steady": [], "adjusted": []}
        for bit in (0, 4, 5, 6):
            row = {
                "name": "max_ss_125C_3v00",
                "host": "SLOW",
                "edge": "rise",
                "sig": f"c2h_data[{bit}]",
                "direction": "returns",
                "hold": 2.0,
            }
            active = f"i_chip_core.matrix_fp32.controller.c2h_data_reg[{bit}]"
            sync = "i_chip_core.matrix_fp32.frontend.reset_sync[1]"
            self.paths["steady"].append(
                {
                    **row,
                    "setup": 3.0,
                    "max_launch": {"net": active, "pin": f"d{bit}/Q", "stages": 4},
                }
            )
            self.paths["adjusted"].append(
                {
                    **row,
                    "setup": -1.5,
                    "max_launch": {"net": sync, "pin": "sync/Q", "stages": 4},
                }
            )

    def test_only_settling_can_use_a_second_cycle(self):
        result = controlled_setup(self.paths, "sync/Q")
        self.assertEqual(result["bits"], [0, 4, 5, 6])
        self.assertEqual(result["minimum_settling_ns"], 38.5)
        self.assertEqual(self.paths["adjusted"][0]["setup"], -1.5)

    def test_wrong_source_or_chain(self):
        for field, value in (
            ("net", "reset_sync[0]"),
            ("pin", "other/Q"),
            ("stages", 3),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                paths = deepcopy(self.paths)
                paths["adjusted"][0]["max_launch"][field] = value
                controlled_setup(paths, "sync/Q")

    def test_real_failure(self):
        for mode, field, value in (
            ("steady", "setup", -0.1),
            ("steady", "hold", -0.1),
            ("adjusted", "hold", -0.1),
            ("adjusted", "setup", -40.1),
        ):
            with self.subTest(mode=mode, field=field), self.assertRaises(ValueError):
                paths = deepcopy(self.paths)
                paths[mode][0][field] = value
                controlled_setup(paths, "sync/Q")

    def test_no_control_or_other_bit_exception(self):
        for signal in ("c2h_valid", "h2c_ready", "c2h_data[3]", "h2c_data[0]"):
            for rows in self.paths.values():
                rows[0]["sig"] = signal
            with self.subTest(signal=signal), self.assertRaises(ValueError):
                controlled_setup(self.paths, "sync/Q")

    def test_direct_bit_requires_the_same_mask_at_every_corner(self):
        for mode, rows in self.paths.items():
            for c, name in enumerate(CORNERS):
                for host in ("FAST", "SLOW"):
                    for edge in ("rise", "fall"):
                        row = deepcopy(rows[0])
                        row.update(sig="c2h_data[7]", name=name, host=host, edge=edge)
                        driver = row["max_launch"]
                        driver.update(stages=0, mask_input="mask/B" if mode == "adjusted" else "mask/A")
                        if mode == "steady":
                            driver.update(pin="d7/Q", net="i_chip_core.matrix_fp32.controller.c2h_data_reg[7]")
                        elif c or host != "SLOW" or edge != "rise":
                            row["setup"] = 1.0
                        rows.append(row)
        result = controlled_setup(self.paths, "sync/Q")
        self.assertEqual(result["bits"], [0, 4, 5, 6, 7])
        self.assertEqual(result["diagnostic_failures"], 5)
        self.assertEqual(result["direct_bit7_mask"], "mask")
        for mode, field, value in (
            ("steady", "mask_input", "different/A"),
            ("steady", "pin", "different/Q"),
            ("adjusted", "pin", "other/Q"),
            ("adjusted", "stages", 4),
            ("adjusted", "mask_input", "mask/A"),
        ):
            with self.subTest(mode=mode, field=field), self.assertRaises(ValueError):
                paths = deepcopy(self.paths)
                paths[mode][-1]["max_launch"][field] = value
                controlled_setup(paths, "sync/Q")
        for rows in self.paths.values():
            rows.pop()
        with self.assertRaises(ValueError):
            controlled_setup(self.paths, "sync/Q")


class RoutedEvidenceTests(unittest.TestCase):
    def test_mask_output_cone_must_be_transparent(self):
        body = """Startpoint: ff (rising edge-triggered flip-flop clocked by link)
  ff/Q (gf180mcu_as_sc_mcu7t3v3__dfxtp_2)
  data (net)
  mask/A (gf180mcu_as_sc_mcu7t3v3__and2_2)
  mask/Y (gf180mcu_as_sc_mcu7t3v3__and2_2)
  wire/A (gf180mcu_as_sc_mcu7t3v3__buff_8)
  wire/Y (gf180mcu_as_sc_mcu7t3v3__buff_8)
  bidir[39].pad/A (gf180mcu_ocd_io__bi_24t)
"""
        self.assertEqual(byte_launch(body)["mask_input"], "mask/A")
        for old, new in (("buff_8", "inv_8"), ("mask/Y", "other/Y"), ("and2_2", "or2_2")):
            self.assertNotIn("mask_input", byte_launch(body.replace(old, new)))

    def test_pulse_inventory_rejects_missing_or_duplicate_edges(self):
        pins = {"ff/CLK", "bank/CLK"}
        pulses = [(pin, edge, "0.5") for pin in pins for edge in ("high", "low")]
        check_pulses(pins, pulses)
        for bad in (pulses[:-1], pulses + pulses[:1], pulses[:-1] + pulses[:1]):
            with self.assertRaises(ValueError):
                check_pulses(pins, bad)
