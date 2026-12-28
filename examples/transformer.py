# SPDX-License-Identifier: Apache-2.0
"""Compare synthetic Q2 projections for one decoder block at batch size one.

Run python3 examples/transformer.py after make runtime in the core shell.
Each projection transfers its own inputs, weights and outputs. Host attention,
KV cache traffic, normalization, gating and residual adds are excluded.
"""
import csv
import sys

from shohin import Matmul, measure

HEADS = 8
HEAD_DIM = 32
WIDTH = HEADS * HEAD_DIM
HIDDEN = 768


def projections(tokens, kv_heads):
    def linear(k, n):
        return Matmul(m=tokens, n=n, k=k, format="q2")

    # Grouped-query attention narrows only the key and value projections.
    kv_width = kv_heads * HEAD_DIM
    return [
        linear(WIDTH, WIDTH),     # query
        linear(WIDTH, kv_width),  # key
        linear(WIDTH, kv_width),  # value
        linear(WIDTH, WIDTH),     # attention output
        linear(WIDTH, HIDDEN),    # gate
        linear(WIDTH, HIDDEN),    # up
        linear(HIDDEN, WIDTH),    # down
    ]


def main():
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["phase", "attention", "tokens", "cycles", "wire_bytes",
                  "cycles_per_token", "bytes_per_token"])
    for phase, tokens in [("prefill", 16), ("decode", 1)]:
        mha = projections(tokens, kv_heads=HEADS)
        gqa = projections(tokens, kv_heads=2)
        # Simulate each shape once, then charge every call in both blocks.
        rows = measure(mha + gqa, backend="rtl", reuse=True)
        for name, block in [("MHA", rows[:len(mha)]), ("GQA", rows[len(mha):])]:
            cycles = sum(r.cycles for r in block)
            wire = sum(r.wire_bytes for r in block)
            out.writerow([phase, name, tokens, cycles, wire, cycles / tokens, wire / tokens])


if __name__ == "__main__":
    main()
