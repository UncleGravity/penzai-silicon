"""Bound the Rev 3 SiLU error on [-10, 10] and emit cross-implementation vectors."""

import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from verification.reference import fp32_matmul as m

LIMIT = 0.004


def error(code):
    x = m.bits_to_f32(code)
    bits = m.apply_act_bits(code, m.ACT_SILU)
    y = m.bits_to_f32(bits)
    return abs(y - x / (1 + math.exp(-x))), code, bits


def bound(sign):
    # The datapath ignores the low eight mantissa bits. On each constant-output
    # interval both extrema are at its ends, except at the minimum of SiLU.
    # Below 2^-10 both magnitudes are bounded by |x|. For |x| >= 8 the
    # approximation is 0 or x, with a monotonically decreasing absolute error.
    peak = max(error(sign | m.f32_to_bits(x)) for x in (8.0, 10.0))
    if sign:
        minimum = m.f32_to_bits(-1.2784645427610737)
        peak = max(peak, *(error(minimum + i) for i in (-1, 0, 1)))
    for code in range(sign | (117 << 23), sign | (130 << 23), 256):
        left, right = error(code), error(code + 255)
        if left[2] != right[2]:
            raise ValueError(f"model no longer constant on interval at {code:#x}")
        peak = max(peak, left, right)
    return dict(max_abs=peak[0], input=hex(peak[1]), output=hex(peak[2]))


def main(out):
    out.mkdir(exist_ok=True, parents=True)
    peaks = [bound(sign) for sign in (0, 1 << 31)]
    summary = dict(limit=LIMIT, intervals=2 * 13 * 32768, peaks=peaks)
    print(json.dumps(summary))
    (out / "bounds.json").write_text(json.dumps(summary, indent=2) + "\n")
    # Both signs and interval ends in the revised segment, with one adjacent
    # interval either side. Check RTL and Shohin against the same bit patterns.
    with (out / "vectors.hex").open("w") as f:
        for start in range(m.f32_to_bits(4.5) - 256, m.f32_to_bits(4.75) + 256, 256):
            for offset in (0, 255, 1 << 31, (1 << 31) + 255):
                code = start + offset
                f.write(f"{code:08x} {m.apply_act_bits(code, m.ACT_SILU):08x}\n")
    if not all(p["max_abs"] < LIMIT for p in peaks):
        raise SystemExit("SiLU exceeds the absolute error budget")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
