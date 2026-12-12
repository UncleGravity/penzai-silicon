"""Keep the diagnostic fast-output table separate from the official pad check."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"))

from pad_load_review import LOADS, PVT_CORNERS, RETURNS, ROOT, envelope, external_loads, fast_tables


FAST = """
timing () {
    related_pin : "A";
    when : "!IE&OE&!SL";
    rise_transition ("test") {
        index_1("0.08, 0.5, 1.0");
        index_2("3, 13");
        values("1.4, 2.4", "1.2, 2.2", "1.3, 2.3");
    }
    fall_transition ("test") {
        index_1("0.08, 0.5, 1.0");
        index_2("3, 13");
        values("0.9, 1.9", "0.8, 1.8", "0.7, 1.7");
    }
}
"""


class PadTransitions(unittest.TestCase):
    def test_reviewed_loads_cover_all_return_pins_without_private_inputs(self):
        loads = external_loads()
        self.assertEqual(set(loads), {pvt for pvt, _ in PVT_CORNERS})
        for pins in loads.values():
            self.assertEqual(set(pins), {signal for signal, _, _ in RETURNS})
            self.assertTrue(all(math.isfinite(pf) and pf > 0 for pf in pins.values()))
        fixture = json.loads(LOADS.read_text())
        manifest = json.loads((ROOT / "releases/sherry-2026-11-27/inputs.json").read_text())
        source = Path(fixture["source"]).relative_to("artifacts/releases/sherry-2026-11-27")
        self.assertEqual(fixture["source_sha256"], manifest[source.as_posix()])

    def test_unreviewed_loads_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = json.loads(LOADS.read_text())
            fixture["external_pf"]["ss_125C_3v00"]["irq"] = 0
            changed = Path(tmp) / "pad-loads.json"
            changed.write_text(json.dumps(fixture, indent=2) + "\n")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                external_loads(changed)

    def test_fast_only_and_all_input_rows(self):
        slow = FAST.replace("!SL", "SL").replace("1.2, 2.2", "5.2, 6.2")
        tables = fast_tables(slow + FAST)
        self.assertEqual(envelope(tables["rise"], 3), [1.2, 1.4])
        self.assertEqual(envelope(tables["fall"], 13), [1.7, 1.9])
        lo, hi = envelope(tables["rise"], 8)
        self.assertAlmostEqual(lo, 1.7)
        self.assertAlmostEqual(hi, 1.9)

    def test_no_load_extrapolation(self):
        for load in (2.99, 13.01):
            with self.assertRaises(ValueError):
                envelope(fast_tables(FAST)["rise"], load)

    def test_no_ambiguous_or_incomplete_table(self):
        for bad in (FAST + FAST, FAST.replace("!SL", "SL"), FAST.replace("0.8, 1.8", "0.8")):
            with self.assertRaises(ValueError):
                fast_tables(bad)
