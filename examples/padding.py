# SPDX-License-Identifier: Apache-2.0
"""Does a zero column help? Keep the 15 useful outputs identical in both runs."""
import numpy as np

from shohin import project


def main():
    rng = np.random.default_rng(803)
    x = rng.integers(-128, 128, (16, 128), dtype=np.int8)
    w = rng.integers(-1, 2, (15, 128), dtype=np.int8)
    padded = np.pad(w, ((0, 1), (0, 0)))
    print("rows   cycles 15→16     bytes 15→16   speedup")
    for m in (1, 2, 4, 8, 16):
        base = project(x[:m], w, backend="rtl")
        trial = project(x[:m], padded, backend="rtl")
        expected = x[:m].astype(np.int32) @ w.T
        np.testing.assert_array_equal(base.output, expected)
        np.testing.assert_array_equal(trial.output[:, :15], expected)
        np.testing.assert_array_equal(trial.output[:, 15], 0)

        a, b = base.measurement, trial.measurement
        print(f"{m:4}   {a.cycles:5} → {b.cycles:4}   {a.wire_bytes:5} → {b.wire_bytes:4}"
              f"    {b.speedup_over(a):.2f}×")


if __name__ == "__main__":
    main()
