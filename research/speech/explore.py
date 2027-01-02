# SPDX-License-Identifier: Apache-2.0
"""Estimate feed-forward projection cost for candidate speech encoders using Shohin RTL."""
import argparse
import csv
import sys

from shohin import Matmul, measure
from shohin.experiments import FORMATS

# (encoder width, hidden width). The first row is the baseline.
CANDIDATES = [
    (176, 704), (192, 640), (160, 768), (176, 640), (192, 576),
    (192, 512), (128, 960), (128, 512), (176, 528), (176, 512),
    (160, 640), (160, 576), (128, 768), (128, 704), (192, 704),
    (192, 768), (160, 704), (176, 768), (176, 576), (128, 640),
]


def sweep(shapes, *, frames=28, pairs=22, format="q2"):
    """Return one row per (width, hidden) for repeated expansion/contraction pairs."""
    if pairs < 1:
        raise ValueError("Expected at least one pair")
    shapes = list(shapes)
    jobs = []
    for width, hidden in shapes:
        jobs.extend((Matmul(frames, hidden, width, format), Matmul(frames, width, hidden, format)))
    results = measure(jobs, reuse=True)
    for (width, hidden), up, down in zip(shapes, results[::2], results[1::2], strict=True):
        cycles = (up.cycles + down.cycles) * pairs
        yield dict(width=width, hidden=hidden, frames=frames, pairs=pairs, format=format,
                   ffn_weights=2 * pairs * width * hidden, tiles=(up.tiles + down.tiles) * pairs,
                   sent=(up.sent + down.sent) * pairs, received=(up.received + down.received) * pairs,
                   cycles=cycles, ms_25mhz=cycles / 25_000)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=28, help="rows after subsampling (default 28)")
    parser.add_argument("--pairs", type=int, default=22, help="feed-forward pairs (default 22)")
    parser.add_argument("--format", choices=FORMATS, default="q2")
    parser.add_argument("--shape", type=int, nargs=2, action="append", metavar=("WIDTH", "HIDDEN"),
                        help="repeat to compare your own shapes instead of the 20 defaults")
    args = parser.parse_args()
    if args.frames < 1 or args.pairs < 1 or any(min(shape) < 1 for shape in args.shape or []):
        parser.error("Dimensions and repeat counts must be positive")
    rows = sweep(args.shape or CANDIDATES, frames=args.frames, pairs=args.pairs, format=args.format)
    first = next(rows)
    writer = csv.DictWriter(sys.stdout, first.keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerow(first)
    writer.writerows(rows)


if __name__ == "__main__":
    main()
