# SPDX-License-Identifier: Apache-2.0
"""Make shared-weight K32 samples for one, two or four live input rows."""

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stimuli


def panels(layers):
    # Penzai pads columns to 16 and splits the M dimension only on multiples
    # of four except the tail. Workload weights count individual K32 bundles.
    data = defaultdict(list)
    for bits, x, w in layers:
        m, k = x.shape
        assert w.shape[1] == k and len(w) % 16 == k % 32 == 0
        assert x.dtype == w.dtype == np.int8 and bits in (2, 4)
        assert (
            (-1 <= w.min() and w.max() <= 1)
            if bits == 2
            else (-8 <= w.min() and w.max() <= 7)
        )
        for r in range(0, m, 4):
            data[bits, min(4, m - r)].append((x[r : r + 4], w))
    return data


def emit(data, output, samples, seed, full_only=False):
    if full_only:
        data = {
            key: val for key, val in data.items() if key[1] == max(k[1] for k in data)
        }
    counts = {
        key: sum(x.shape[1] // 32 * (len(w) // 16) for x, w in layers)
        for key, layers in data.items()
    }
    rng = random.Random(seed)
    # Represent every possible tail and weight format at least once.
    quota = dict.fromkeys(counts, 1)
    assert len(quota) <= samples
    for _ in range(samples - len(quota)):
        quota[max(counts, key=lambda k: counts[k] / (quota[k] + 0.5))] += 1
    with output.open("w") as f, output.with_suffix(".csv").open("w", newline="") as g:
        meta = csv.writer(g, lineterminator="\n")
        meta.writerow(["q4", "rows", "count", "samples"])
        for key in sorted(data):
            bits, rows = key
            total, num = counts[key], quota[key]
            meta.writerow([int(bits == 4), rows, total, num])
            extents = np.cumsum(
                [x.shape[1] // 32 * (len(w) // 16) for x, w in data[key]]
            )
            for i in range(num):
                idx = rng.randrange(i * total // num, (i + 1) * total // num)
                p = int(np.searchsorted(extents, idx, side="right"))
                x, w = data[key][p]
                col, block = divmod(
                    idx - int(extents[p - 1] if p else 0), x.shape[1] // 32
                )
                for j in range(32 * block, 32 * (block + 1)):
                    a = x[:, j].tobytes().ljust(4, b"\0")[::-1].hex()
                    v = w[col * 16 : (col + 1) * 16, j][::-1].tobytes().hex()
                    f.write(f"{int(bits == 4)} {rows} {a} {v}\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audio", type=Path)
    p.add_argument("--gguf", type=Path)
    p.add_argument("--silicon", type=Path, default=Path.cwd())
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--groups", type=int, default=48)
    p.add_argument("--seed", type=int, default=37)
    p.add_argument("--all-clips", action="store_true")
    args = p.parse_args()
    if not (args.audio or args.gguf):
        p.error("Choose --audio and/or --gguf")
    args.out.mkdir(parents=True, exist_ok=False)
    for folder in ("rtl", "gate", "more"):
        (args.out / folder).mkdir()

    def write(name, layers, main=True):
        data = panels(layers)
        emit(
            data,
            args.out / ("rtl" if main else "more") / (name + ".txt"),
            args.groups,
            args.seed,
        )
        if main:
            emit(data, args.out / "gate" / (name + ".txt"), 8, args.seed, True)

    if args.audio:
        for arm in ("conv_int4", "ffn_int4"):
            write(arm, stimuli.speech(args.audio, arm, "ls_dev_clean-203"))
            if args.all_clips:
                for file in sorted(args.audio.glob(arm + "-*.npz")):
                    suffix = file.stem[len(arm) + 1 :]
                    if suffix != "ls_dev_clean-203":
                        write(file.stem, stimuli.speech(args.audio, arm, suffix), False)
    if args.gguf:
        sys.path.insert(0, str(args.silicon))
        from verification.benchmarks.validate_fp32_models import index_gguf

        ref = args.silicon / "artifacts/ml/runs/bonsai-block-20261118/reference"
        with args.gguf.open("rb") as f:
            if (
                hashlib.file_digest(f, "sha256").hexdigest()
                != json.loads((ref / "replay.json").read_text())["model_sha256"]
            ):
                raise ValueError("GGUF does not match activation capture")
        index = index_gguf(args.gguf)
        for m in (1, 8, 16):
            write(f"bonsai{m}", stimuli.bonsai(ref, args.gguf, m, index))


if __name__ == "__main__":
    main()
