# SPDX-License-Identifier: Apache-2.0
"""Arithmetic and operand-read lower bounds under one 32-bit SRAM grant per clock."""

import csv

import numpy as np


def estimate(layers, rows, cols, mode):
    """Consume both halves of a packed 16-column K32 panel before moving on.

    Rows advance in lockstep. Extra slices are needed if any row is active.
    The replay buffer holds the second half of Q2 words and the same X rows.
    In alternate mode each physical row updates two independent sets of sums
    on successive products with one held weight vector. Only count live rows.
    Count no reuse across adjacent 16-column panels.
    """
    replay = mode == "replay"
    alternate = mode == "alternate"
    assert (cols == 8 and not alternate) or (cols == 16 and not replay)
    groups = active = extra = weight_reads = x_reads = 0
    for bits, x, w in layers:
        m, k = x.shape
        n = len(w)
        assert n % 16 == k % 32 == 0 and bits in (2, 4)
        bundles = (m + rows - 1) // rows
        # Time multiplexing changes only how often the weights are fetched.
        weight_bundles = (bundles + 1) // 2 if alternate else bundles
        groups += bundles * (n // cols) * (k // 32)
        if bits == 4:
            # An incomplete last bundle has inactive rows.
            live = np.logical_or.reduceat(x != 0, np.arange(0, m, rows), axis=0).sum(
                axis=0
            )
            has_min = np.any(w.reshape(-1, cols, k) == -8, axis=1)
            active += int(live.sum()) * (n // cols)
            extra += int(live @ has_min.sum(axis=0))
        # Q2 shares a word across both halves. Q4 uses a separate word for each.
        reread = cols == 8 and not replay
        weight_reads += (
            weight_bundles * n * k * bits // 32 * (2 if reread and bits == 2 else 1)
        )
        x_reads += m * (n // 16) * (k // 4) * (2 if reread else 1)

    grants = weight_reads + x_reads
    booth = groups * 33 + active
    magnitude = groups * 33 + 2 * active + extra
    return {
        "shape": f"{rows}x{cols}",
        "mode": mode,
        "extra_bytes": (64 + 32 * rows if replay else 42 * rows if alternate else 0),
        "weight_reads": weight_reads,
        "x_reads": x_reads,
        "grants": grants,
        "booth": booth,
        "magnitude": magnitude,
        "serial": groups * 33 + 3 * active,
        "fourth_steps": extra,
        "booth_floor": max(grants, booth),
        "magnitude_floor": max(grants, magnitude),
    }


def sweep(layers, dest):
    """Save issue clocks and grants for each shape, including the isolated row."""
    with dest.open("w", newline="") as f:
        writer = None
        for r, c in [(1, 16), (1, 8), (2, 8), (2, 16), (4, 8)]:
            for mode in ("plain", "replay" if c == 8 else "alternate"):
                row = estimate(layers, r, c, mode)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
