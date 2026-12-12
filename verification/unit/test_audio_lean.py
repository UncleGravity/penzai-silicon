"""Dense, serial Profile 2 Rev 3 costs checked against gated Verilator."""

import unittest

from verification.benchmarks.audio_intent.lean import _tile_cycles, estimate


class LeanTests(unittest.TestCase):
    def test_dense_engine_stats(self):
        # Gated endpoint STATS with K64 scales and all activation codes +1.
        self.assertEqual(_tile_cycles(16, 64, 128, 2, True), 21441)
        self.assertEqual(_tile_cycles(16, 64, 64, 2, False), 11885)
        self.assertEqual(_tile_cycles(16, 64, 128, 4, False), 33665)

    def test_ffn_timing(self):
        # Measured MARK_DELTA immediately after reset saves two initial clocks.
        for m, width, hidden, bits, clocks in (
            (17, 64, 128, 2, 123566),
            (75, 176, 704, 2, 7575208),
            (16, 192, 704, 4, 2438602),
        ):
            result = estimate(m, width, hidden, 1, bits)
            self.assertEqual(result["serial_cycles"], clocks + 2)
            self.assertEqual(result["serial_ms"], (clocks + 2) / 25000)

    def test_two_ffn_pairs(self):
        result = estimate(75)
        self.assertEqual(result["macs"], 11 * 4 * 75 * 176 * 704)
        self.assertEqual(result["padded_macs"], 11 * 2 * 75 * (192 + 176) * 704)
        self.assertEqual(result["tiles"], 4400)
        self.assertEqual(result["wire_bytes"], 22_181_940)

    def test_reject_unsupported(self):
        for options in ({"frames": 0}, {"frames": 1, "bits": 3}):
            with self.assertRaises(ValueError):
                estimate(**options)
