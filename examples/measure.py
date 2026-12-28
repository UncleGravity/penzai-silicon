# SPDX-License-Identifier: Apache-2.0
"""Measure Q2 feed-forward projections at 25 MHz. Run from a built Shohin checkout."""
import csv
import sys

from shohin import Matmul, measure

FRAMES = 28        # after subsampling
PAIRS = 11 * 2     # two feed-forward blocks per encoder layer
# (encoder width, hidden width). The first row is the baseline.
CANDIDATES = [
    (176, 704), (192, 640), (160, 768), (176, 640), (192, 576),
    (192, 512), (128, 960), (128, 512), (176, 528), (176, 512),
    (160, 640), (160, 576), (128, 768), (128, 704), (192, 704),
    (192, 768), (160, 704), (176, 768), (176, 576), (128, 640),
]


def projections(width, hidden):
    # Use logical dimensions. Shohin handles padding in each direction.
    return Matmul(FRAMES, hidden, width), Matmul(FRAMES, width, hidden)


def main():
    jobs = [op for shape in CANDIDATES for op in projections(*shape)]
    rows = iter(measure(jobs, backend="rtl", reuse=True))
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["width", "hidden", "ffn_weights", "tiles", "sent", "received", "cycles", "ms_25mhz"])
    for width, hidden in CANDIDATES:
        up, down = next(rows), next(rows)
        cycles = (up.cycles + down.cycles) * PAIRS
        out.writerow([width, hidden, 2 * PAIRS * width * hidden, (up.tiles + down.tiles) * PAIRS,
                      (up.sent + down.sent) * PAIRS, (up.received + down.received) * PAIRS,
                      cycles, cycles / 25_000])


if __name__ == "__main__":
    main()
