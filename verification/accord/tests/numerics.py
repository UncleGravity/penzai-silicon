# SPDX-License-Identifier: Apache-2.0
"""Check two host rounding contracts at actual wire boundaries."""
import subprocess

import numpy as np

from ..core.quantization import quantize_k32, quantize_rows
from ..host.capture import HOST, pair, raw_projection, tensor_input
from ..shohin.schedule import schedule


def check():
    # Put a tie and its FP32 neighbor in adjacent rows. -5.5 alone cannot
    # distinguish the two rounding rules. -6.5 can.
    x = np.zeros((6, 64), dtype=np.float32)
    x[:3, 0] = 127
    x[:3, 1] = [-5.5, np.nextafter(np.float32(-5.5), np.float32(0)), -6.5]
    x[:3, 2] = -x[:3, 1]
    x[3, :3] = [17, 8.5, -8.5]  # division by the FP16 scale gives 63, not 64
    x[4, 0] = 127 * 2**-25
    x[5, 0] = 128 * 2**-25
    x[5, 32] = 190 * 2**-24  # rounds to a subnormal scale and saturates

    sx, codes = quantize_k32(x)
    np.testing.assert_array_equal(sx[:, 0].view(np.uint16), [0x3c00] * 3 + [0x3049, 0, 1])
    np.testing.assert_array_equal(codes[:4, 1:3], [[-6, 6], [-5, 5], [-7, 7], [63, -63]])
    np.testing.assert_array_equal(codes[4:, 0], [0, 64])
    if codes[5, 32] != 127:
        raise ValueError("Missing saturation")

    # A single nonzero Q2 weight selects column 1. Both transports must
    # consume the independently checked codes and scales before projecting.
    exe = HOST / "capture"
    weights = bytes([0, 0x3c, 0x59] + [0x55] * 15)
    data = weights + tensor_input(x)
    args = ("tensor", 1, 64, len(x))
    packed = pair(exe, "seq", args, tensors=data)

    # Speech sends prequantized rows and applies scales on the host.
    scale, rows = quantize_rows(x)
    np.testing.assert_array_equal(rows[:, 1], [-6, -5, -6, 63, 0, 0])
    if scale[4, 0] != 2**-24 or rows[4, 0] != 64:
        raise ValueError("Wrong minimum row scale")
    raw = bytes([0, 1] + [0] * 62) + rows.tobytes() + rows[:, 1].astype("<i4").tobytes()
    speech = pair(exe, "seq", ("raw", 1, 64, len(x)), tensors=raw)
    print(schedule("numerics", packed.trace + speech.trace), flush=True)

    # A recording may be wider than the synthetic fixture limit of 8192.
    wide = np.ones((1, 3, 8193), np.int8)
    sums, _ = raw_projection(exe, wide, wide[0, :1])
    np.testing.assert_array_equal(sums, 8193)

    # The selected column ignores most values. Check a wrong scale and
    # an unused activation still fail even if the final output would match.
    corruptions = [(len(weights) + x.nbytes + 2, b"FP16 scale bits[1]"),
                   (-1, f"INT8 activation[{x.size - 1}]".encode())]
    for offset, message in corruptions:
        bad = bytearray(data)
        bad[offset] ^= 1
        proc = subprocess.run([exe, "seq", "cpu", *map(str, args)], input=bad, capture_output=True, timeout=30)
        if proc.returncode != 1 or message not in proc.stderr:
            raise ValueError(f"Expected rejection of {message!r}, got {proc.stderr!r}")
