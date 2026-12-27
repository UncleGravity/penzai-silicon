# SPDX-License-Identifier: Apache-2.0
"""Independent FP32 -> FP16 scale -> signed INT8 reference conversions."""
import numpy as np


def peak_scale(x):
    if x.dtype != np.float32 or not np.isfinite(x).all():
        raise ValueError("Expected finite FP32 activations")
    peak = np.max(np.abs(x), axis=-1, keepdims=True)
    with np.errstate(over="raise"):
        return (peak / np.float32(127)).astype(np.float16)


def quantize_k32(x):
    """The runtime stores one scale per 32 values. A zero scale clears the block."""
    if x.ndim != 2 or not x.size or x.shape[1] % 32:
        raise ValueError("Expected complete K32 blocks in each row")
    blocks = x.reshape(x.shape[0], -1, 32)
    scale = peak_scale(blocks)
    ratio = np.divide(blocks, scale.astype(np.float32), out=np.zeros_like(blocks), where=scale != 0)
    # Ties away from zero. Adding 0.5 in FP32 can round a predecessor up to a tie.
    magnitude = np.floor(np.abs(ratio).astype(np.float64) + 0.5)
    codes = np.copysign(np.minimum(magnitude, 127), ratio).astype(np.int8)
    return scale[..., 0], codes.reshape(x.shape)


def row_scale(x):
    """The speech exports floor each row scale at 2^-24 and use ties to even."""
    return np.maximum(peak_scale(x).astype(np.float32), np.float32(2**-24))


def row_codes(x, scale):
    return np.clip(np.rint(x / scale), -127, 127).astype(np.int8)


def quantize_rows(x):
    scale = row_scale(x)
    return scale, row_codes(x, scale)
