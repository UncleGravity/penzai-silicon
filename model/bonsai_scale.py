"""Exact oracle for the isolated Bonsai block-scale experiment.

The accumulator is a signed 104-bit integer in units of 2**-48. This is
Penzai's exact scaled sum followed by one truncating FP32 conversion, not
GGML's floating-point reduction order or the production matrix ISA.
"""

import math
import struct

MIN_ACC, MAX_ACC = -(1 << 103), (1 << 103) - 1


class ScaleFault(ValueError):
    pass


def half_units(bits):
    """Decode through Python's binary16 converter, independently of RTL fields."""
    if type(bits) is not int or not 0 <= bits <= 0xffff:
        raise ValueError("FP16 input must be a 16-bit integer")
    value = struct.unpack('<e', struct.pack('<H', bits))[0]
    if not math.isfinite(value):
        raise ScaleFault("Nonfinite FP16 scale")
    return int(math.ldexp(value, 24))


def emit_f32(accumulator):
    if type(accumulator) is not int or not MIN_ACC <= accumulator <= MAX_ACC:
        raise ValueError("Accumulator is not signed104")
    if accumulator == 0:
        return 0
    magnitude = abs(accumulator)
    leading = magnitude.bit_length() - 1
    significand = (magnitude >> (leading - 23) if leading >= 23
                   else magnitude << (23 - leading))
    return ((int(accumulator < 0) << 31) | ((leading + 127 - 48) << 23)
            | (significand & 0x7fffff))


def update(accumulator, dot, scale_x, scale_w):
    if type(accumulator) is not int or not MIN_ACC <= accumulator <= MAX_ACC:
        raise ValueError("Accumulator is not signed104")
    if type(dot) is not int or not -4096 <= dot <= 4096:
        raise ScaleFault("Dot is outside the ternary32 x INT8 bound")
    result = accumulator + half_units(scale_x) * half_units(scale_w) * dot
    if not MIN_ACC <= result <= MAX_ACC:
        raise ScaleFault("Signed104 addition overflow")
    return result, emit_f32(result)


def projection_terms(weight_row, activation_row, k):
    """Read original Q2_g64/Q8_g32 bytes; no ASIC or FPGA issue packing."""
    if k % 64 or len(weight_row) != k // 64 * 18 or len(activation_row) != k // 32 * 34:
        raise ValueError("Invalid original projection row geometry")
    for block in range(k // 32):
        wbase, xbase = block // 2 * 18, block * 34
        sw = int.from_bytes(weight_row[wbase:wbase + 2], 'little')
        sx = int.from_bytes(activation_row[xbase:xbase + 2], 'little')
        dot = 0
        for column in range(32):
            index = block % 2 * 32 + column
            code = (weight_row[wbase + 2 + index // 4] >> (2 * (index % 4))) & 3
            if code == 3:
                raise ValueError("Reserved original Q2 code")
            x = int.from_bytes(activation_row[xbase + 2 + column:xbase + 3 + column],
                               'little', signed=True)
            dot += (code - 1) * x
        yield dot, sx, sw
