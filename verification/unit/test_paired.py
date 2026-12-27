"""Keep the first-silicon known answers independent of the arithmetic model."""

import struct
import unittest

from verification.reference import fp32_matmul as m
from verification.silicon import paired


class PairedExample(unittest.TestCase):
    def test_pair_and_tail(self):
        expected = struct.unpack("<48f", paired.EXPECTED)
        self.assertEqual(len(set(expected)), 48)
        self.assertNotIn(0.0, expected)
        for start, rows in ((0, 3), (0, 1), (1, 1), (2, 1)):
            with self.subTest(start=start, rows=rows):
                ram = bytearray(m.PROFILE2_CAPACITY)
                for address, payload in (
                    (m.X_BASE, m.pack_inputs_int8(paired.X[start:start + rows])),
                    (m.SX_BASE, m.pack_fp16_scales(paired.SX[start:start + rows])),
                    (m.BANK0_BASE, m.pack_weights(paired.W, m.WFORMAT_Q8_0)),
                    (m.SW_BASE, m.pack_fp16_scales(paired.SW)),
                ):
                    ram[address:address + len(payload)] = payload
                m.execute_tile(ram, m.FP32Descriptor(rows, 16, 64, wformat=m.WFORMAT_Q8_0,
                                                    wscale_group=m.WSCALE_K32))
                self.assertEqual(ram[m.Y_BASE:m.Y_BASE + rows * 64],
                                 paired.EXPECTED[start * 64:(start + rows) * 64])
