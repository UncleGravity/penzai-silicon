"""Bit-exact Python reference for the Shohin accelerator (two rows of 16 lanes).

Implements docs/spec/fp32-block-matmul.md:
  - Single framed CRC-32C V3 protocol: INFO (0), READ (1), WRITE (2), RUN (3),
    STATS (4), WAIT (5), MAX_TRANSFER_BYTES = 4096
  - Non-blocking RUN (returns ACCEPT + DONE on launch) with concurrent host WRITE
    into the idle weight bank (!WBANK) through the 1-bank/clk arbiter
  - Hardware telemetry counters returned by STATS (status/busy/active_wbank,
    cycles_total, cycles_compute, cycles_wait, sram_ops)
  - Single operation BLOCK_SCALE_FP32 (Op = 4) with 5 weight formats.
    Rates below are per active row of 16 lanes, excluding load and scaling cycles.
      0 = Q1_0     (1-bit binary, 1 cyc/k, 16 MACs/clk)
      1 = Q2_0     (2-bit ternary, 1 cyc/k, 16 MACs/clk)
      2 = SHERRY34 (5-bit 3:4 ternary, 1 cyc/k, 16 MACs/clk)
      3 = Q4_0     (4-bit GGUF q-8 in [-8,+7], 2 Booth cyc/k, 8 MACs/clk)
      4 = Q8_0     (8-bit signed [-128,+127], 4 Booth cyc/k, 4 MACs/clk)
  - Exact K32 dot * FP16(Sx) * FP16(Sw) -> truncated FP32 term (exp in [79, 177])
  - Deterministic ascending-k accumulation using Penzai's truncating fadd.v (MANT_W=23)
  - In-place FP32 accumulators & final outputs in Bank 3 (0x3000..0x3fff)
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from . import memory_transfer as wire

# Wire protocol opcodes & statuses (Profile-2 Rev 2, version = 3)
PROTO_VERSION = 3
OP_INFO = 0
OP_READ = 1
OP_WRITE = 2
OP_RUN = 3
OP_STATS = 4
OP_WAIT = 5

STATUS_ACCEPT = 0x00
STATUS_DONE = 0x01
STATUS_BAD_HEADER = 0x80
STATUS_BAD_ARGUMENT = 0x81
STATUS_OUT_OF_RANGE = 0x82
STATUS_BAD_CRC = 0x83
STATUS_COMPUTE_FAULT = 0x84
STATUS_BUSY = 0x85

OP_BLOCK_SCALE_FP32 = 4

CAP_SHERRY34 = 0x008
CAP_BLOCK_SCALE_FP32 = 0x010
CAP_Q1_0 = 0x020
CAP_Q4_0 = 0x040
CAP_Q8_0 = 0x080
CAP_PINGPONG_OVERLAP = 0x100
CAP_TELEMETRY_STATS = 0x200
CAP_K_EXT_256 = 0x400
CAP_EPILOGUE_ACT_REQUANT = 0x800
PROFILE2_CAPABILITIES = (
    CAP_SHERRY34
    | CAP_BLOCK_SCALE_FP32
    | CAP_Q1_0
    | CAP_Q4_0
    | CAP_Q8_0
    | CAP_PINGPONG_OVERLAP
    | CAP_TELEMETRY_STATS
    | CAP_K_EXT_256
    | CAP_EPILOGUE_ACT_REQUANT
)
PROFILE2_LAYOUT = 2
PROFILE2_REV = 3
PROFILE2_LANES = 16
PROFILE2_CAPACITY = 16384
PROFILE2_MAX_TRANSFER_BYTES = 4096
PROFILE2_MAX_DIMS = 16 | (64 << 8) | (256 << 16)

# 3-bit WFORMAT encoding (control[11:9])
WFORMAT_Q1_0 = 0
WFORMAT_Q2_0 = 1
WFORMAT_SHERRY34 = 2
WFORMAT_Q4_0 = 3
WFORMAT_Q8_0 = 4

# 2-bit WSCALE_GROUP encoding (control[13:12])
WSCALE_K64 = 0
WSCALE_K128 = 1
WSCALE_K32 = 2

# 2-bit ACT_MODE encoding (control[16:15], Rev 3)
ACT_NONE = 0
ACT_RELU = 1
ACT_SILU = 2

FLAG_FIRST = 1 << 8
FLAG_WBANK = 1 << 14
FLAG_REQUANT = 1 << 17

# Fixed Profile-2 scratchpad addresses
BANK0_BASE = 0x0000
BANK1_BASE = 0x1000
X_BASE = 0x2000
SW_BASE = 0x2800
SX_BASE = 0x2A00
Y_BASE = 0x3000

VALID_K = (32, 64, 96, 128, 160, 192, 224, 256)
VALID_WFORMATS = (WFORMAT_Q1_0, WFORMAT_Q2_0, WFORMAT_SHERRY34, WFORMAT_Q4_0, WFORMAT_Q8_0)
VALID_ACT_MODES = (ACT_NONE, ACT_RELU, ACT_SILU)


class ScaleFault(ValueError):
    """Runtime numeric fault (non-finite FP16 scale or non-finite Bank-3 FP32 prior)."""


class DescriptorError(ValueError):
    """Invalid descriptor structure or argument (maps to BAD_ARGUMENT)."""


def f32_to_bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def bits_to_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def f16_to_bits(value: float) -> int:
    return struct.unpack("<H", struct.pack("<e", float(value)))[0]


def bits_to_f16(bits: int) -> float:
    return struct.unpack("<e", struct.pack("<H", bits & 0xFFFF))[0]


def decode_fp16(bits: int) -> tuple[int, int, int]:
    """Return (sign, mant_11bit, exp_unbiased_for_int_mant) where val = (-1)^s * mant * 2^exp."""
    bits &= 0xFFFF
    sign = (bits >> 15) & 1
    exp5 = (bits >> 10) & 0x1F
    frac = bits & 0x3FF
    if exp5 == 0x1F:
        raise ScaleFault(f"Non-finite FP16 scale: {bits:#06x}")
    if exp5 == 0:
        return sign, frac, -24
    return sign, (1 << 10) | frac, exp5 - 25


def scale_dot_to_fp32_bits(dot: int, sx_bits: int, sw_bits: int) -> int:
    """Convert exact K32 dot * FP16(Sx) * FP16(Sw) to truncated FP32 bits.

    Supports all 5 weight formats (dot in [-524288, +524288]):
      max |dot| * 2047 * 2047 = 2,196,876,689,408 < 2^41 (41-bit unsigned product).
      Unbiased FP32 exponent is guaranteed in [79, 177] (strictly normal, never subnormal/inf).
    """
    if not -524288 <= dot <= 524288:
        raise ValueError(f"K32 dot {dot} outside 21-bit signed range [-524288, 524288]")
    sign_x, mant_x, exp_x = decode_fp16(sx_bits)
    sign_w, mant_w, exp_w = decode_fp16(sw_bits)

    mag_prod = abs(dot) * mant_x * mant_w
    if mag_prod == 0:
        return 0x00000000

    sign = sign_x ^ sign_w ^ (1 if dot < 0 else 0)
    lead = mag_prod.bit_length() - 1  # 0..40
    exp_t = 127 + exp_x + exp_w + lead
    assert 1 <= exp_t <= 254, f"Unexpected out-of-range term exponent {exp_t}"

    if lead >= 23:
        sig = mag_prod >> (lead - 23)
    else:
        sig = mag_prod << (23 - lead)
    frac = sig & 0x7FFFFF
    return (sign << 31) | (exp_t << 23) | frac


def penzai_fadd_bits(a_bits: int, b_bits: int) -> int:
    """Bit-exact model of the Shohin floating-point adder (EXP_W=8, MANT_W=23, truncating)."""
    a_bits &= 0xFFFFFFFF
    b_bits &= 0xFFFFFFFF
    sa = (a_bits >> 31) & 1
    sb = (b_bits >> 31) & 1
    ea = (a_bits >> 23) & 0xFF
    eb = (b_bits >> 23) & 0xFF
    ma = a_bits & 0x7FFFFF
    mb = b_bits & 0x7FFFFF

    if ea == 0xFF or eb == 0xFF:
        raise ScaleFault(f"Non-finite FP32 operand in fadd: a={a_bits:#010x}, b={b_bits:#010x}")

    a_zero = (ea == 0)
    b_zero = (eb == 0)
    if a_zero and b_zero:
        return 0x00000000
    if a_zero:
        return b_bits
    if b_zero:
        return a_bits

    if ea >= eb:
        exp_big = ea
        exp_diff = ea - eb
        mant_big = (1 << 23) | ma
        mant_small = (1 << 23) | mb
        sign_big = sa
        sign_small = sb
    else:
        exp_big = eb
        exp_diff = eb - ea
        mant_big = (1 << 23) | mb
        mant_small = (1 << 23) | ma
        sign_big = sb
        sign_small = sa

    mant_small_aligned = 0 if exp_diff > 24 else (mant_small >> exp_diff)

    if sign_big == sign_small:
        mant_sum = mant_big + mant_small_aligned
        res_sign = sign_big
    elif mant_big >= mant_small_aligned:
        mant_sum = mant_big - mant_small_aligned
        res_sign = sign_big
    else:
        mant_sum = mant_small_aligned - mant_big
        res_sign = sign_small

    if mant_sum == 0:
        return (res_sign << 31)

    lead = mant_sum.bit_length() - 1
    if lead > 23:
        shift = lead - 23
        mant_norm = mant_sum >> shift
        exp_out = exp_big + shift
    else:
        shift = 23 - lead
        mant_norm = mant_sum << shift
        exp_out = exp_big - shift

    if exp_out <= 0:
        return (res_sign << 31)
    if exp_out >= 255:
        return (res_sign << 31) | (0xFE << 23) | 0x7FFFFF
    return (res_sign << 31) | (exp_out << 23) | (mant_norm & 0x7FFFFF)


def update_fp32(acc_bits: int, dot: int, sx_bits: int, sw_bits: int) -> int:
    """One K32 block accumulation step: acc <- fadd(acc, term(dot, Sx, Sw))."""
    if ((acc_bits >> 23) & 0xFF) == 0xFF:
        raise ScaleFault(f"Non-finite FP32 accumulator: {acc_bits:#010x}")
    term_bits = scale_dot_to_fp32_bits(dot, sx_bits, sw_bits)
    return penzai_fadd_bits(acc_bits, term_bits)


# ==================== REV 3 STREAMING EPILOGUE (ACT + K32 REQUANT) ====================

_SILU_BASE = (
    1024, 1151, 1275, 1391, 1497, 1592, 1674, 1745,
    1804, 1853, 1893, 1925, 1951, 1972, 1988, 2001,
    2011, 2019, 2026, 2030, 2034, 2037, 2040, 2042,
    2043, 2044, 2045, 2046, 2046, 2047, 2047, 2047,
)
_SILU_DIFF = (
    127, 124, 116, 106, 95, 82, 71, 59,
    49, 40, 32, 26, 21, 16, 13, 10,
    8, 6, 5, 4, 3, 3, 2, 1,
    1, 1, 1, 0, 1, 0, 0, 0,
)
_RQ_SX_MANT = (73, 138, 202, 267, 331, 396, 460, 525, 589, 654, 718, 783, 847, 912, 976, 9)
_RQ_RECIP = (1911, 1804, 1710, 1624, 1547, 1476, 1413, 1353, 1300, 1249, 1203, 1160, 1120, 1083, 1048, 1015)


def apply_act_bits(x_bits: int, act_mode: int) -> int:
    """Bit-exact model of fp32_epilogue.sv activation (NONE / RELU / 32-seg PWL SILU)."""
    x_bits &= 0xFFFFFFFF
    if act_mode == ACT_NONE:
        return x_bits
    sx = (x_bits >> 31) & 1
    ex = (x_bits >> 23) & 0xFF
    mx = x_bits & 0x7FFFFF
    if act_mode == ACT_RELU:
        return 0 if sx else x_bits
    if act_mode != ACT_SILU:
        raise ValueError(f"Invalid act_mode={act_mode}")
    if ex == 0:
        return 0
    if ex >= 130:
        return 0 if sx else x_bits
    u_shift = 129 - ex
    u10 = 0 if u_shift >= 10 else (((1 << 9) | (mx >> 14)) >> u_shift)
    seg = (u10 >> 5) & 0x1F
    frac = u10 & 0x1F
    sig_pos = _SILU_BASE[seg] + ((_SILU_DIFF[seg] * frac) >> 5)
    sig_val = (2048 - sig_pos) if sx else sig_pos
    mant16 = (1 << 15) | (mx >> 8)
    prod = mant16 * sig_val
    lead = prod.bit_length() - 1
    exp_out = ex + lead - 26
    if exp_out <= 0:
        return sx << 31
    if lead >= 23:
        norm = prod >> (lead - 23)
    else:
        norm = prod << (23 - lead)
    return (sx << 31) | (exp_out << 23) | (norm & 0x7FFFFF)


def requant_k32_block(y32_bits: list[int]) -> tuple[int, list[int]]:
    """Bit-exact model of fp32_epilogue.sv K32 FP32 -> (FP16 Sx bits, 32 signed INT8s)."""
    assert len(y32_bits) == 32
    max_abs = max(u & 0x7FFFFFFF for u in y32_bits)
    max_exp = (max_abs >> 23) & 0xFF
    b = (max_abs >> 19) & 0xF
    bump = 1 if b == 15 else 0
    sx_exp_s = max_exp - 119 + bump
    if max_exp == 0 or sx_exp_s <= 0:
        return 0x0000, [0] * 32
    if sx_exp_s >= 31:
        sx_bits = 0x7BFF
        max_exp_eff = 149
        recip = 1015
    else:
        sx_bits = (sx_exp_s << 10) | _RQ_SX_MANT[b]
        max_exp_eff = max_exp
        recip = _RQ_RECIP[b]

    qs: list[int] = []
    for u in y32_bits:
        sign = (u >> 31) & 1
        ey = (u >> 23) & 0xFF
        my = (1 << 7) | ((u >> 16) & 0x7F)
        if ey == 0:
            qm = 0
        elif ey > max_exp_eff:
            qm = 127
        else:
            dexp = max_exp_eff - ey
            if dexp >= 8:
                qm = 0
            else:
                sh = 11 + dexp
                prod = my * recip
                qr = (prod + (1 << (sh - 1))) >> sh
                qm = 127 if qr > 127 else qr
        qs.append(-qm if (sign and qm != 0) else qm)
    return sx_bits, qs


# ==================== RADIX-4 BOOTH HELPER (VERIFICATION) ====================

def booth_r4_digits(w: int, num_slices: int) -> list[int]:
    """Decompose a signed 2*num_slices-bit two's-complement weight into Radix-4 Booth digits in {-2,-1,0,+1,+2}."""
    bits = 2 * num_slices
    mask = (1 << bits) - 1
    u = w & mask
    digits = []
    for s in range(num_slices):
        b0 = 0 if s == 0 else ((u >> (2 * s - 1)) & 1)
        b1 = (u >> (2 * s)) & 1
        b2 = (u >> (2 * s + 1)) & 1
        digits.append(-2 * b2 + b1 + b0)
    return digits


# ==================== WIRE PROTOCOL HELPERS (REV 2) ====================

def proto_request(opcode: int, address: int = 0, length: int = 0) -> list[int]:
    """Encode a 4-word CRC-32C Profile-2 Rev 2 command header (version = 3)."""
    if opcode in (OP_INFO, OP_STATS, OP_WAIT):
        if address != 0 or length != 0:
            raise ValueError(f"Opcode {opcode} requires zero address and length")
    elif opcode == OP_RUN:
        if address != 0 or length != 32:
            raise ValueError("RUN requires address=0 and length=32")
    elif opcode in (OP_READ, OP_WRITE):
        if address % 4 or length < 4 or length % 4 or length > PROFILE2_MAX_TRANSFER_BYTES or address + length > PROFILE2_CAPACITY:
            raise ValueError(f"Invalid transfer range addr={address:#x} len={length}")
    else:
        raise ValueError(f"Unknown Profile-2 opcode {opcode}")
    words = [0x4D000000 | (PROTO_VERSION << 16) | (opcode << 8), address, length]
    return words + [wire.crc32c(wire.words_to_bytes(words))]


def decode_stats(frame: bytes) -> dict:
    """Decode a 24-byte (20B payload + 4B CRC) STATS response frame."""
    payload = wire.decode_data(frame, 20)
    w0, cyc_tot, cyc_cmp, cyc_wait, sram_ops = wire.bytes_to_words(payload)
    return {
        "busy": bool(w0 & 1),
        "last_valid": bool((w0 >> 1) & 1),
        "active_wbank": (w0 >> 2) & 1,
        "last_done_status": (w0 >> 3) & 0xFF,
        "cycles_total": cyc_tot,
        "cycles_compute": cyc_cmp,
        "cycles_wait": cyc_wait,
        "sram_ops": sram_ops,
    }


# ==================== PACKING & UNPACKING (5 WEIGHT FORMATS) ====================

def pack_inputs_int8(x_mk) -> bytes:
    """Pack signed INT8 activations X[M, K] row-major into Bank 2 (0x2000)."""
    out = bytearray()
    for row in x_mk:
        for val in row:
            iv = int(val)
            if not -128 <= iv <= 127:
                raise ValueError(f"Activation {iv} outside INT8 [-128, 127]")
            out.append(iv & 0xFF)
    return bytes(out)


def pack_fp16_scales(scales_2d) -> bytes:
    """Pack row-major FP16 scale values (floats or uint16 bit patterns) as little-endian bytes."""
    out = bytearray()
    for row in scales_2d:
        for val in row:
            bits = val if isinstance(val, int) else f16_to_bits(val)
            out.extend(int(bits & 0xFFFF).to_bytes(2, "little"))
    return bytes(out)


def _validate_weight_matrix(weights_kn) -> tuple[int, int]:
    k = len(weights_kn)
    if k not in VALID_K:
        raise ValueError(f"K={k} not in {VALID_K}")
    n = len(weights_kn[0])
    if not 1 <= n <= 64 or any(len(row) != n for row in weights_kn):
        raise ValueError(f"Invalid weight shape ({k}, {n})")
    return k, n


def pack_weights_q1(weights_kn) -> bytes:
    """Pack W[K, N] in {-1, +1} into 16-lane GGUF Q1_0 words (0=-1, 1=+1; 2 K-rows/word)."""
    k, n = _validate_weight_matrix(weights_kn)
    panels = (n + 15) // 16
    words: list[int] = []
    for p in range(panels):
        for r in range(0, k, 2):
            word = 0
            for half in range(2):
                for lane in range(16):
                    col = p * 16 + lane
                    w = int(weights_kn[r + half][col]) if col < n else -1
                    if w not in (-1, 1):
                        raise ValueError(f"Invalid Q1_0 binary weight {w} at ({r+half},{col})")
                    bit = 1 if w == 1 else 0
                    word |= bit << (half * 16 + lane)
            words.append(word)
    return wire.words_to_bytes(words)


def unpack_weights_q1(data: bytes, n: int, k: int) -> list[list[int]]:
    panels = (n + 15) // 16
    words = wire.bytes_to_words(data[: 2 * panels * k])
    out = [[0] * n for _ in range(k)]
    for p in range(panels):
        for j in range(k // 2):
            word = words[p * (k // 2) + j]
            for half in range(2):
                for lane in range(16):
                    col = p * 16 + lane
                    if col < n:
                        bit = (word >> (half * 16 + lane)) & 1
                        out[2 * j + half][col] = 1 if bit else -1
    return out


def pack_weights_q2(weights_kn) -> bytes:
    """Pack W[K, N] in {-1, 0, +1} into 16-lane GGUF/Penzai Q2_0 words (00=-1, 01=0, 10=+1)."""
    k, n = _validate_weight_matrix(weights_kn)
    panels = (n + 15) // 16
    code_map = {-1: 0, 0: 1, 1: 2}
    words: list[int] = []
    for p in range(panels):
        for r in range(k):
            word = 0
            for lane in range(16):
                col = p * 16 + lane
                w = int(weights_kn[r][col]) if col < n else 0
                if w not in code_map:
                    raise ValueError(f"Invalid ternary weight {w} at ({r},{col})")
                word |= code_map[w] << (2 * lane)
            words.append(word)
    return wire.words_to_bytes(words)


def unpack_weights_q2(data: bytes, n: int, k: int) -> list[list[int]]:
    panels = (n + 15) // 16
    words = wire.bytes_to_words(data[: 4 * panels * k])
    decode_map = {0: -1, 1: 0, 2: 1, 3: 0}
    out = [[0] * n for _ in range(k)]
    for p in range(panels):
        for r in range(k):
            word = words[p * k + r]
            for lane in range(16):
                col = p * 16 + lane
                if col < n:
                    out[r][col] = decode_map[(word >> (2 * lane)) & 3]
    return out


def _encode_sherry_quartet(q4: tuple[int, int, int, int]) -> int:
    zeros = [i for i, v in enumerate(q4) if v == 0]
    if len(zeros) != 1 or any(v not in (-1, 0, 1) for v in q4):
        raise ValueError(f"Quartet {q4} is not exact 3:4 ternary")
    z = zeros[0]
    signs = [1 if v < 0 else 0 for i, v in enumerate(q4) if i != z]
    return z | (signs[0] << 2) | (signs[1] << 3) | (signs[2] << 4)


def _decode_sherry_code(code: int, k_in_q: int) -> int:
    z = code & 3
    if z == k_in_q:
        return 0
    if k_in_q == 0:
        neg = (code >> 2) & 1
    elif k_in_q == 1:
        neg = ((code >> 2) & 1) if z == 0 else ((code >> 3) & 1)
    elif k_in_q == 2:
        neg = ((code >> 3) & 1) if z < 2 else ((code >> 4) & 1)
    else:
        neg = (code >> 4) & 1
    return -1 if neg else 1


def pack_weights_sherry16(weights_kn) -> bytes:
    """Pack 3:4 W[K, N] into 16-lane SHERRY34 words (5 words = 20 B per 8 K-rows per panel)."""
    k, n = _validate_weight_matrix(weights_kn)
    panels = (n + 15) // 16
    words: list[int] = []
    for p in range(panels):
        for r8 in range(0, k, 8):
            chunk160 = 0
            for q_idx in range(2):
                r0 = r8 + q_idx * 4
                for lane in range(16):
                    col = p * 16 + lane
                    if col < n:
                        q4 = (
                            int(weights_kn[r0][col]),
                            int(weights_kn[r0 + 1][col]),
                            int(weights_kn[r0 + 2][col]),
                            int(weights_kn[r0 + 3][col]),
                        )
                        code = _encode_sherry_quartet(q4)
                    else:
                        code = 0
                    bit_pos = q_idx * 80 + lane * 5
                    chunk160 |= code << bit_pos
            for w_idx in range(5):
                words.append((chunk160 >> (32 * w_idx)) & 0xFFFFFFFF)
    return wire.words_to_bytes(words)


def unpack_weights_sherry16(data: bytes, n: int, k: int) -> list[list[int]]:
    panels = (n + 15) // 16
    words_per_panel = 5 * (k // 8)
    words = wire.bytes_to_words(data[: 4 * panels * words_per_panel])
    out = [[0] * n for _ in range(k)]
    for p in range(panels):
        base = p * words_per_panel
        for g8 in range(k // 8):
            chunk160 = 0
            for w_idx in range(5):
                chunk160 |= words[base + g8 * 5 + w_idx] << (32 * w_idx)
            for q_idx in range(2):
                for lane in range(16):
                    col = p * 16 + lane
                    if col < n:
                        code = (chunk160 >> (q_idx * 80 + lane * 5)) & 0x1F
                        for k_in_q in range(4):
                            out[g8 * 8 + q_idx * 4 + k_in_q][col] = _decode_sherry_code(code, k_in_q)
    return out


def pack_weights_q4(weights_kn) -> bytes:
    """Pack signed 4-bit W[K, N] in [-8, +7] as GGUF Q4_0 nibbles (q = w + 8 in 0..15; 2 words/row/panel)."""
    k, n = _validate_weight_matrix(weights_kn)
    panels = (n + 15) // 16
    if panels * (k // 32) > 16:
        raise ValueError(f"Q4_0 tile (N={n}, K={k}) exceeds 4 KiB weight bank ({panels * k * 8} B > 4096 B)")
    words: list[int] = []
    for p in range(panels):
        for r in range(k):
            w_lo = 0
            w_hi = 0
            for lane in range(16):
                col = p * 16 + lane
                w = int(weights_kn[r][col]) if col < n else 0
                if not -8 <= w <= 7:
                    raise ValueError(f"Invalid Q4_0 weight {w} at ({r},{col}); expected [-8, +7]")
                q = (w + 8) & 0xF
                if lane < 8:
                    w_lo |= q << (4 * lane)
                else:
                    w_hi |= q << (4 * (lane - 8))
            words.append(w_lo)
            words.append(w_hi)
    return wire.words_to_bytes(words)


def unpack_weights_q4(data: bytes, n: int, k: int) -> list[list[int]]:
    panels = (n + 15) // 16
    words = wire.bytes_to_words(data[: 8 * panels * k])
    out = [[0] * n for _ in range(k)]
    for p in range(panels):
        for r in range(k):
            w_lo = words[(p * k + r) * 2]
            w_hi = words[(p * k + r) * 2 + 1]
            for lane in range(16):
                col = p * 16 + lane
                if col < n:
                    q = ((w_lo >> (4 * lane)) if lane < 8 else (w_hi >> (4 * (lane - 8)))) & 0xF
                    out[r][col] = q - 8
    return out


def pack_weights_q8(weights_kn) -> bytes:
    """Pack signed INT8 W[K, N] in [-128, +127] into 16-lane Q8_0 words (4 words/row/panel; fits <=4 KiB bank)."""
    k, n = _validate_weight_matrix(weights_kn)
    panels = (n + 15) // 16
    if panels * (k // 32) > 8:
        raise ValueError(f"Q8_0 tile (N={n}, K={k}) exceeds 4 KiB weight bank ({panels * k * 16} B > 4096 B)")
    words: list[int] = []
    for p in range(panels):
        for r in range(k):
            for grp in range(4):
                w32 = 0
                for sub in range(4):
                    lane = grp * 4 + sub
                    col = p * 16 + lane
                    w = int(weights_kn[r][col]) if col < n else 0
                    if not -128 <= w <= 127:
                        raise ValueError(f"Invalid Q8_0 weight {w} at ({r},{col}); expected [-128, +127]")
                    w32 |= (w & 0xFF) << (8 * sub)
                words.append(w32)
    return wire.words_to_bytes(words)


def unpack_weights_q8(data: bytes, n: int, k: int) -> list[list[int]]:
    panels = (n + 15) // 16
    words = wire.bytes_to_words(data[: 16 * panels * k])
    out = [[0] * n for _ in range(k)]
    for p in range(panels):
        for r in range(k):
            base = (p * k + r) * 4
            for grp in range(4):
                w32 = words[base + grp]
                for sub in range(4):
                    lane = grp * 4 + sub
                    col = p * 16 + lane
                    if col < n:
                        b = (w32 >> (8 * sub)) & 0xFF
                        out[r][col] = b - 256 if b >= 128 else b
    return out


def pack_weights(weights_kn, wformat: int) -> bytes:
    if wformat == WFORMAT_Q1_0:
        return pack_weights_q1(weights_kn)
    if wformat == WFORMAT_Q2_0:
        return pack_weights_q2(weights_kn)
    if wformat == WFORMAT_SHERRY34:
        return pack_weights_sherry16(weights_kn)
    if wformat == WFORMAT_Q4_0:
        return pack_weights_q4(weights_kn)
    if wformat == WFORMAT_Q8_0:
        return pack_weights_q8(weights_kn)
    raise ValueError(f"Unsupported wformat: {wformat}")


def unpack_weights(data: bytes, n: int, k: int, wformat: int) -> list[list[int]]:
    if wformat == WFORMAT_Q1_0:
        return unpack_weights_q1(data, n, k)
    if wformat == WFORMAT_Q2_0:
        return unpack_weights_q2(data, n, k)
    if wformat == WFORMAT_SHERRY34:
        return unpack_weights_sherry16(data, n, k)
    if wformat == WFORMAT_Q4_0:
        return unpack_weights_q4(data, n, k)
    if wformat == WFORMAT_Q8_0:
        return unpack_weights_q8(data, n, k)
    raise ValueError(f"Unsupported wformat: {wformat}")


# ==================== DESCRIPTOR & 16 KiB SRAM SIMULATOR ====================

@dataclass(frozen=True)
class FP32Descriptor:
    m: int
    n: int
    k: int
    first: bool = True
    wformat: int = WFORMAT_Q2_0
    wscale_group: int = WSCALE_K64
    wbank: int = 0
    act_mode: int = ACT_NONE
    requant_to_bank2: bool = False

    def encode_words(self) -> list[int]:
        validate_descriptor(self)
        control = (
            OP_BLOCK_SCALE_FP32
            | (FLAG_FIRST if self.first else 0)
            | ((self.wformat & 7) << 9)
            | ((self.wscale_group & 3) << 12)
            | (FLAG_WBANK if self.wbank else 0)
            | ((self.act_mode & 3) << 15)
            | (FLAG_REQUANT if self.requant_to_bank2 else 0)
        )
        dims = (self.m & 0xFF) | ((self.n & 0xFF) << 8) | ((self.k & 0xFFFF) << 16)
        return [control, dims, 0, 0, 0, 0, 0, 0]

    def encode_with_crc(self) -> list[int]:
        words = self.encode_words()
        return words + [wire.crc32c(wire.words_to_bytes(words))]


def validate_descriptor(desc: FP32Descriptor) -> None:
    if not 1 <= desc.m <= 16:
        raise DescriptorError(f"M={desc.m} outside 1..16")
    if not 1 <= desc.n <= 64:
        raise DescriptorError(f"N={desc.n} outside 1..64")
    if desc.k not in VALID_K:
        raise DescriptorError(f"K={desc.k} not in {VALID_K}")
    if desc.wformat not in VALID_WFORMATS:
        raise DescriptorError(f"Invalid wformat={desc.wformat}")
    if desc.wscale_group not in (WSCALE_K64, WSCALE_K128, WSCALE_K32):
        raise DescriptorError(f"Invalid wscale_group={desc.wscale_group}")
    if desc.wbank not in (0, 1):
        raise DescriptorError(f"Invalid wbank={desc.wbank}")
    if desc.act_mode not in VALID_ACT_MODES:
        raise DescriptorError(f"Invalid act_mode={desc.act_mode}")
    panels = (desc.n + 15) // 16
    blocks = desc.k // 32
    if desc.wformat == WFORMAT_Q4_0 and panels * blocks > 16:
        raise DescriptorError(f"Q4_0 tile (N={desc.n}, K={desc.k}) exceeds 4 KiB weight bank")
    if desc.wformat == WFORMAT_Q8_0 and panels * blocks > 8:
        raise DescriptorError(f"Q8_0 tile (N={desc.n}, K={desc.k}) exceeds 4 KiB weight bank")
    if desc.m * blocks > 64:
        raise DescriptorError(f"Tile (M={desc.m}, K={desc.k}) exceeds 2 KiB Bank-2 X buffer")
    if desc.wscale_group == WSCALE_K32 and blocks * desc.n > 256:
        raise DescriptorError(f"K32 Sw scales (K={desc.k}, N={desc.n}) exceed 512 B Bank-2 Sw buffer")
    if desc.requant_to_bank2 and (desc.n % 32 != 0):
        raise DescriptorError(f"requant_to_bank2 requires N in {{32, 64}}, got N={desc.n}")


def decode_descriptor(words: list[int]) -> FP32Descriptor:
    if len(words) != 8:
        raise DescriptorError("Descriptor must be 8 words")
    control, dims = words[0], words[1]
    if any(w != 0 for w in words[2:]):
        raise DescriptorError("Reserved descriptor words 2..7 must be zero")
    if (control & 0xFF) != OP_BLOCK_SCALE_FP32:
        raise DescriptorError(f"Expected opcode {OP_BLOCK_SCALE_FP32}, got {control & 0xFF}")
    if control & ~0x3FFFF:
        raise DescriptorError(f"Reserved control bits set: {control:#x}")
    desc = FP32Descriptor(
        m=dims & 0xFF,
        n=(dims >> 8) & 0xFF,
        k=(dims >> 16) & 0xFFFF,
        first=bool(control & FLAG_FIRST),
        wformat=(control >> 9) & 7,
        wscale_group=(control >> 12) & 3,
        wbank=1 if (control & FLAG_WBANK) else 0,
        act_mode=(control >> 15) & 3,
        requant_to_bank2=bool(control & FLAG_REQUANT),
    )
    validate_descriptor(desc)
    return desc


def wscale_rows(k: int, wscale_group: int) -> int:
    if wscale_group == WSCALE_K32:
        return k // 32
    if wscale_group == WSCALE_K64:
        return (k + 63) // 64
    if wscale_group == WSCALE_K128:
        return (k + 127) // 128
    raise ValueError(f"Invalid wscale_group={wscale_group}")


def execute_tile(sram: bytearray, desc: FP32Descriptor) -> None:
    """Execute one Profile-2 Rev 3 BLOCK_SCALE_FP32 tile in-place on a 16 KiB scratchpad."""
    if len(sram) != PROFILE2_CAPACITY:
        raise ValueError(f"Scratchpad must be {PROFILE2_CAPACITY} bytes")
    validate_descriptor(desc)

    w_base = BANK1_BASE if desc.wbank else BANK0_BASE
    weights = unpack_weights(bytes(sram[w_base : w_base + 4096]), desc.n, desc.k, desc.wformat)

    num_blocks = desc.k // 32
    gw_rows = wscale_rows(desc.k, desc.wscale_group)

    sx_mat = [
        [
            int.from_bytes(sram[SX_BASE + 2 * (m * num_blocks + b) : SX_BASE + 2 * (m * num_blocks + b) + 2], "little")
            for b in range(num_blocks)
        ]
        for m in range(desc.m)
    ]
    sw_mat = [
        [
            int.from_bytes(sram[SW_BASE + 2 * (g * desc.n + n) : SW_BASE + 2 * (g * desc.n + n) + 2], "little")
            for n in range(desc.n)
        ]
        for g in range(gw_rows)
    ]

    results: list[int] = []
    for m in range(desc.m):
        x_row = [
            int.from_bytes(sram[X_BASE + m * desc.k + j : X_BASE + m * desc.k + j + 1], "little", signed=True)
            for j in range(desc.k)
        ]
        for n in range(desc.n):
            if desc.first:
                acc = 0x00000000
            else:
                off = Y_BASE + 4 * (m * desc.n + n)
                acc = int.from_bytes(sram[off : off + 4], "little")
                if ((acc >> 23) & 0xFF) == 0xFF:
                    raise ScaleFault(f"Non-finite Bank-3 prior at ({m},{n}): {acc:#010x}")
            for b in range(num_blocks):
                dot = 0
                base_k = b * 32
                for j in range(32):
                    dot += x_row[base_k + j] * weights[base_k + j][n]
                if desc.wscale_group == WSCALE_K32:
                    g_w = b
                elif desc.wscale_group == WSCALE_K64:
                    g_w = b >> 1
                else:
                    g_w = b >> 2
                acc = update_fp32(acc, dot, sx_mat[m][b], sw_mat[g_w][n])
            acc = apply_act_bits(acc, desc.act_mode)
            results.append(acc)

    for idx, word in enumerate(results):
        off = Y_BASE + 4 * idx
        sram[off : off + 4] = word.to_bytes(4, "little")

    if desc.requant_to_bank2:
        out_blocks = desc.n // 32
        sx_idx = 0
        for r in range(desc.m):
            for b in range(out_blocks):
                base_idx = r * desc.n + b * 32
                blk_y = results[base_idx : base_idx + 32]
                sx_bits, qs = requant_k32_block(blk_y)
                sram[SX_BASE + 2 * sx_idx : SX_BASE + 2 * sx_idx + 2] = sx_bits.to_bytes(2, "little")
                x_off = X_BASE + r * desc.n + b * 32
                for j, q in enumerate(qs):
                    sram[x_off + j] = q & 0xFF
                sx_idx += 1


def v3_info_words(max_transfer_bytes: int = PROFILE2_MAX_TRANSFER_BYTES) -> list[int]:
    return [
        PROFILE2_CAPACITY,
        max_transfer_bytes,
        PROFILE2_CAPABILITIES,
        wire.MATMUL_JOB_RECORD_WORDS,
        PROFILE2_LAYOUT,
        PROFILE2_MAX_DIMS,
        PROFILE2_LANES,
        PROFILE2_REV,
    ]
