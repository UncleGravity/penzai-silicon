"""Unit tests for the Profile-2 Rev 3 bit-exact FP32 model (all 5 formats + Booth identity)."""

import math
import random
import unittest

from verification.reference import fp32_matmul as m


class TestFP32MatmulRev2(unittest.TestCase):
    def test_booth_r4_exact_for_all_q4_and_q8(self):
        # Exhaustive proof over all 16 Q4_0 values and all 256 Q8_0 values!
        for w in range(-8, 8):
            d = m.booth_r4_digits(w, 2)
            self.assertTrue(all(x in (-2, -1, 0, 1, 2) for x in d))
            self.assertEqual(d[0] + 4 * d[1], w)
        for w in range(-128, 128):
            d = m.booth_r4_digits(w, 4)
            self.assertTrue(all(x in (-2, -1, 0, 1, 2) for x in d))
            self.assertEqual(d[0] + 4 * d[1] + 16 * d[2] + 64 * d[3], w)

    def test_term_exponent_bounds_through_q8(self):
        # Minimum nonzero: dot=1, subnormal 2^-24 * 2^-24 -> exp=79
        bits_min = m.scale_dot_to_fp32_bits(1, 0x0001, 0x0001)
        self.assertEqual((bits_min >> 23) & 0xFF, 79)
        # Maximum Q8_0: dot=32*128*128=524288, max finite FP16=65504 (0x7BFF) * 65504 -> exp=177
        bits_max = m.scale_dot_to_fp32_bits(524288, 0x7BFF, 0x7BFF)
        self.assertEqual((bits_max >> 23) & 0xFF, 177)
        bits_neg = m.scale_dot_to_fp32_bits(-524288, 0x7BFF, 0x7BFF)
        self.assertEqual(bits_neg, bits_max | (1 << 31))

    def test_fadd_edge_cases(self):
        self.assertEqual(m.penzai_fadd_bits(0, 0), 0)
        one = m.f32_to_bits(1.0)
        neg_one = m.f32_to_bits(-1.0)
        self.assertEqual(m.penzai_fadd_bits(one, 0), one)
        self.assertEqual(m.penzai_fadd_bits(0, neg_one), neg_one)
        self.assertEqual(m.penzai_fadd_bits(one, neg_one) & 0x7FFFFFFF, 0)
        # Overflow saturates to +/- max normal FP32
        big = 0x7F7FFFFF
        self.assertEqual(m.penzai_fadd_bits(big, big), 0x7F7FFFFF)
        # Non-finite raises ScaleFault
        with self.assertRaises(m.ScaleFault):
            m.penzai_fadd_bits(0x7F800000, one)

    def test_pack_unpack_all_five_formats(self):
        rng = random.Random(42)
        K, N = 64, 37
        w1 = [[rng.choice([-1, 1]) for _ in range(N)] for _ in range(K)]
        self.assertEqual(m.unpack_weights(m.pack_weights(w1, m.WFORMAT_Q1_0), N, K, m.WFORMAT_Q1_0), w1)

        w2 = [[rng.choice([-1, 0, 1]) for _ in range(N)] for _ in range(K)]
        self.assertEqual(m.unpack_weights(m.pack_weights(w2, m.WFORMAT_Q2_0), N, K, m.WFORMAT_Q2_0), w2)

        wsh = [[0] * N for _ in range(K)]
        for c in range(N):
            for g in range(0, K, 4):
                z = rng.randrange(4)
                for j in range(4):
                    wsh[g + j][c] = 0 if j == z else rng.choice([-1, 1])
        self.assertEqual(m.unpack_weights(m.pack_weights(wsh, m.WFORMAT_SHERRY34), N, K, m.WFORMAT_SHERRY34), wsh)

        w4 = [[rng.randint(-8, 7) for _ in range(N)] for _ in range(K)]
        self.assertEqual(m.unpack_weights(m.pack_weights(w4, m.WFORMAT_Q4_0), N, K, m.WFORMAT_Q4_0), w4)

        w8 = [[rng.randint(-128, 127) for _ in range(N)] for _ in range(K)]
        self.assertEqual(m.unpack_weights(m.pack_weights(w8, m.WFORMAT_Q8_0), N, K, m.WFORMAT_Q8_0), w8)

    def test_q8_bank_fit_validation(self):
        # N=32, K=128 -> 2 panels * 4 blocks = 8 -> exact 4 KiB fit (valid)
        d_ok = m.FP32Descriptor(m=4, n=32, k=128, wformat=m.WFORMAT_Q8_0, wscale_group=m.WSCALE_K32)
        self.assertEqual(m.decode_descriptor(d_ok.encode_words()), d_ok)
        # N=64, K=64 -> 4 panels * 2 blocks = 8 -> exact 4 KiB fit (valid)
        d_ok2 = m.FP32Descriptor(m=4, n=64, k=64, wformat=m.WFORMAT_Q8_0, wscale_group=m.WSCALE_K32)
        self.assertEqual(m.decode_descriptor(d_ok2.encode_words()), d_ok2)
        # N=33, K=128 -> 3 panels * 4 blocks = 12 > 8 -> exceeds 4 KiB (invalid)
        with self.assertRaises(m.DescriptorError):
            m.validate_descriptor(m.FP32Descriptor(m=1, n=33, k=128, wformat=m.WFORMAT_Q8_0))

    def test_execute_tile_q4_and_q8_accuracy(self):
        rng = random.Random(77)
        for fmt, lo, hi, K, N in (
            (m.WFORMAT_Q4_0, -8, 7, 128, 32),
            (m.WFORMAT_Q8_0, -128, 127, 64, 32),
        ):
            M = 3
            x = [[rng.randint(-128, 127) for _ in range(K)] for _ in range(M)]
            w = [[rng.randint(lo, hi) for _ in range(N)] for _ in range(K)]
            sx = [[m.f16_to_bits(rng.uniform(-0.5, 0.5)) for _ in range(K // 32)] for _ in range(M)]
            sw = [[m.f16_to_bits(rng.uniform(-0.5, 0.5)) for _ in range(N)] for _ in range(K // 32)]

            sram = bytearray(16384)
            w_bytes = m.pack_weights(w, fmt)
            sram[m.BANK0_BASE : m.BANK0_BASE + len(w_bytes)] = w_bytes
            x_bytes = m.pack_inputs_int8(x)
            sram[m.X_BASE : m.X_BASE + len(x_bytes)] = x_bytes
            sw_bytes = m.pack_fp16_scales(sw)
            sram[m.SW_BASE : m.SW_BASE + len(sw_bytes)] = sw_bytes
            sx_bytes = m.pack_fp16_scales(sx)
            sram[m.SX_BASE : m.SX_BASE + len(sx_bytes)] = sx_bytes

            desc = m.FP32Descriptor(m=M, n=N, k=K, first=True, wformat=fmt, wscale_group=m.WSCALE_K32, wbank=0)
            m.execute_tile(sram, desc)

            # Compare against float64 reference
            num_sq, den_sq = 0.0, 0.0
            for r in range(M):
                for c in range(N):
                    ref = 0.0
                    for b in range(K // 32):
                        dot = sum(x[r][b * 32 + j] * w[b * 32 + j][c] for j in range(32))
                        ref += dot * m.bits_to_f16(sx[r][b]) * m.bits_to_f16(sw[b][c])
                    off = m.Y_BASE + 4 * (r * N + c)
                    got = m.bits_to_f32(int.from_bytes(sram[off : off + 4], "little"))
                    num_sq += (got - ref) ** 2
                    den_sq += ref ** 2
            rel_l2 = math.sqrt(num_sq / den_sq)
            self.assertLess(rel_l2, 1e-5)

    def test_proto_4kib_burst_and_stats_request(self):
        hdr = m.proto_request(m.OP_WRITE, m.BANK0_BASE, 4096)
        self.assertEqual(len(hdr), 4)
        self.assertEqual(len(m.proto_request(m.OP_STATS)), 4)
        self.assertEqual(len(m.proto_request(m.OP_WAIT)), 4)
        with self.assertRaises(ValueError):
            m.proto_request(m.OP_WRITE, 0, 4100)

    def test_rev3_k256_and_bank_limits(self):
        # Valid Rev 3 shapes: audio d_model=192 SHERRY34, max Q2_0 8x64x256, max Q4_0 8x32x256, max Q8_0 8x16x256
        for desc in (
            m.FP32Descriptor(m=10, n=64, k=192, wformat=m.WFORMAT_SHERRY34, wscale_group=m.WSCALE_K64, act_mode=m.ACT_SILU, requant_to_bank2=True),
            m.FP32Descriptor(m=8, n=64, k=256, wformat=m.WFORMAT_Q2_0, wscale_group=m.WSCALE_K64, act_mode=m.ACT_RELU, requant_to_bank2=True),
            m.FP32Descriptor(m=8, n=32, k=256, wformat=m.WFORMAT_Q4_0, wscale_group=m.WSCALE_K32, requant_to_bank2=True),
            m.FP32Descriptor(m=8, n=16, k=256, wformat=m.WFORMAT_Q8_0, wscale_group=m.WSCALE_K32),
        ):
            self.assertEqual(m.decode_descriptor(desc.encode_words()), desc)
        # Invalid Rev 3 boundaries
        for bad in (
            m.FP32Descriptor(m=11, n=32, k=192, wformat=m.WFORMAT_Q1_0),        # M*K = 2112 > 2048 B Bank-2 X
            m.FP32Descriptor(m=4, n=64, k=160, wformat=m.WFORMAT_Q4_0),         # Q4_0 4*5 = 20 > 16 (4 KiB W)
            m.FP32Descriptor(m=4, n=64, k=160, wformat=m.WFORMAT_Q1_0, wscale_group=m.WSCALE_K32),  # 5*64=320 > 256 Sw
            m.FP32Descriptor(m=4, n=48, k=64, requant_to_bank2=True),           # requant requires N in {32, 64}
            m.FP32Descriptor(m=4, n=32, k=64, act_mode=3),                      # invalid act_mode
        ):
            with self.assertRaises(m.DescriptorError):
                m.validate_descriptor(bad)

    def test_rev3_silu_and_requant_accuracy(self):
        for i in range(-1000, 1001):
            x = i * 0.01
            xb = m.f32_to_bits(x)
            xf32 = m.bits_to_f32(xb)
            relu_got = m.bits_to_f32(m.apply_act_bits(xb, m.ACT_RELU))
            self.assertEqual(relu_got, max(0.0, xf32))
            silu_got = m.bits_to_f32(m.apply_act_bits(xb, m.ACT_SILU))
            silu_ref = x / (1.0 + math.exp(-x))
            self.assertLess(abs(silu_got - silu_ref), 0.004)
        # Zero block -> Sx=0, all q=0
        sx0, q0 = m.requant_k32_block([0] * 32)
        self.assertEqual((sx0, q0), (0, [0] * 32))
        # Normal block -> rel L2 < 2%
        rng = random.Random(99)
        vec = [rng.gauss(0.0, 2.5) for _ in range(32)]
        sx_b, qs = m.requant_k32_block([m.f32_to_bits(v) for v in vec])
        sx_f = m.bits_to_f16(sx_b)
        err = math.sqrt(sum((q * sx_f - v) ** 2 for q, v in zip(qs, vec)) / sum(v * v for v in vec))
        self.assertLess(err, 0.02)


if __name__ == "__main__":
    unittest.main()
