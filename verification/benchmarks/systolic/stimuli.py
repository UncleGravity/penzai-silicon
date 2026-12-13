# SPDX-License-Identifier: Apache-2.0
"""Representative K32 groups for the PE testbench, using captured signed operands."""

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

import bounds
import numpy as np


def speech(folder, arm, clip):
    with (
        np.load(folder / f"{arm}.npz") as weights,
        np.load(folder / f"{arm}-{clip}.npz") as trace,
    ):
        for key in trace.files:
            if key.endswith(".q") and not key.endswith(".linear_pos.q"):
                name = key[:-2]
                yield (
                    int(weights[name + ".bits"]),
                    trace[key],
                    weights[name + ".weight"],
                )


def bonsai(ref, gguf, positions, index):
    offset, tensors = index
    for file in sorted((ref / f"m{positions}").glob("*/activations.q8")):
        (k, n), fmt, rel = tensors[f"blk.3.{file.parent.name}.weight"]
        assert fmt == 42 and k % 64 == 0
        x = (
            np.fromfile(file, np.int8)
            .reshape(positions, k // 32, 34)[:, :, 2:]
            .reshape(positions, k)
        )
        raw = np.memmap(gguf, np.uint8, "r", offset + rel, (n, k // 64, 18))
        # Each K64 block starts with an FP16 scale, followed by four 2-bit codes per byte.
        w = ((raw[:, :, 2:, None] >> np.arange(0, 8, 2, dtype=np.uint8)) & 3).reshape(
            n, k
        )
        yield 2, x, w.astype(np.int8) - 1


def emit(layers, dest, lanes, groups, seed):
    rng = random.Random(seed)
    counts = {2: 0, 4: 0}
    spans = []
    layers = sorted(layers, key=lambda t: t[0])
    for bits, x, w in layers:
        m, k = x.shape
        n = len(w)
        assert (
            x.dtype == w.dtype == np.int8
            and w.shape[1] == k
            and k % 32 == n % lanes == 0
        )
        assert (
            (-1 <= w.min() and w.max() <= 1)
            if bits == 2
            else (-8 <= w.min() and w.max() <= 7)
        )
        size = m * (n // lanes) * (k // 32)
        spans.append((sum(counts.values()), bits, x, w))
        counts[bits] += size
    total = sum(counts.values())
    assert total >= groups
    bounds.sweep(layers, dest.with_suffix(".csv"))
    # Stratify over the full set of (row, panel, K32) tuples, not over layer names.
    observed = {2: 0, 4: 0}
    with dest.open("w") as f:
        p = 0
        for i in range(groups):
            idx = rng.randrange(i * total // groups, (i + 1) * total // groups)
            while p + 1 < len(spans) and idx >= spans[p + 1][0]:
                p += 1
            start, bits, x, w = spans[p]
            panel, b = divmod(idx - start, x.shape[1] // 32)
            r, c = divmod(panel, len(w) // lanes)
            observed[bits] += 1
            for j in range(32 * b, 32 * (b + 1)):
                vector = w[c * lanes : (c + 1) * lanes, j]
                f.write(
                    f"{int(bits == 4)} {int(x[r, j]) & 255:02x} {vector[::-1].tobytes().hex()}\n"
                )
    print(
        dest.name,
        "full groups",
        counts,
        "sampled",
        observed,
        "sha256",
        hashlib.sha256(dest.read_bytes()).hexdigest(),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--audio", type=Path, help="directory from verify_penzai.py --wide --trace"
    )
    p.add_argument(
        "--clip", default="ls_dev_clean-203", help="paired audio trace suffix"
    )
    p.add_argument("--gguf", type=Path, help="Bonsai-2-2B Q2_0 GGUF")
    p.add_argument("--silicon", type=Path, default=Path.cwd())
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--lanes", type=int, choices=(8, 16), default=16)
    p.add_argument("--groups", type=int, default=253)
    p.add_argument("--seed", type=int, default=37)
    a = p.parse_args()
    if not (a.audio or a.gguf) or min(a.lanes, a.groups) <= 0:
        p.error("Select --audio and/or --gguf with positive lane and group counts")
    a.out.mkdir(parents=True, exist_ok=False)
    if a.audio:
        for arm in ("conv_int4", "ffn_int4"):
            emit(
                speech(a.audio, arm, a.clip),
                a.out / f"{arm}.txt",
                a.lanes,
                a.groups,
                a.seed,
            )
    if a.gguf:
        sys.path.insert(0, str(a.silicon))
        from verification.benchmarks.validate_fp32_models import index_gguf

        ref = a.silicon / "artifacts/ml/runs/bonsai-block-20261118/reference"
        expected = json.loads((ref / "replay.json").read_text())["model_sha256"]
        with a.gguf.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("GGUF does not match activation capture")
        index = index_gguf(a.gguf)
        for m in (1, 8, 16):
            emit(
                bonsai(ref, a.gguf, m, index),
                a.out / f"bonsai{m}.txt",
                a.lanes,
                a.groups,
                a.seed,
            )


if __name__ == "__main__":
    main()
