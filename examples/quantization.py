# SPDX-License-Identifier: Apache-2.0
"""Separate the RTL cost of a format from the numerical cost of a quantizer."""
import numpy as np

from shohin import Matmul, measure, project


def main():
    m, n, k = 8, 64, 128
    # Each format has its own generated fixture. Compare cost only.
    jobs = [Matmul(m, n, k, fmt) for fmt in ("q1", "q2", "sherry", "q4", "q8")]
    print("format    cycles   sent B   received B")
    for r in measure(jobs, backend="rtl"):
        print(f"{r.format:7} {r.cycles:8} {r.sent:8} {r.received:12}")

    # Hold the input and original weights fixed. This toy Q2 quantizer uses
    # one mean absolute weight per output channel as a host-side scale.
    rng = np.random.default_rng(803)
    x = rng.integers(-127, 128, (m, k), dtype=np.int8)
    w = rng.normal(size=(n, k)).astype(np.float32)
    scale = np.abs(w).mean(axis=1, keepdims=True)
    codes = np.clip(np.rint(w / scale), -1, 1).astype(np.int8)
    result = project(x, codes, backend="rtl")
    np.testing.assert_array_equal(result.output, x.astype(np.int32) @ codes.T)
    reference = x @ w.T
    approx = result.output * scale.T
    error = np.linalg.norm(approx - reference) / np.linalg.norm(reference)
    print(f"Q2 integer sums match. Relative output error from ternarization: {error:.2%}")


if __name__ == "__main__":
    main()
