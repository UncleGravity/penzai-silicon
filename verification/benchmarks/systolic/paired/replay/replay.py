# SPDX-License-Identifier: Apache-2.0
"""Replay captured speech and Bonsai projections using Penzai and the actual Shohin endpoint."""

import argparse
import ctypes as ct
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np


def library(path):
    lib = ct.CDLL(str(path.resolve()))
    lib.replay.argtypes = [ct.c_void_p] * 4 + [ct.c_uint32] * 6 + [ct.c_void_p] * 2
    lib.replay.restype = ct.c_int
    return lib


def speech(folder, arm, clip):
    with (
        np.load(folder / f"{arm}.npz") as weights,
        np.load(folder / f"{arm}-{clip}.npz") as trace,
    ):
        for key in trace.files:
            if key.endswith(".q") and not key.endswith(".linear_pos.q"):
                name = key[:-2]
                yield (
                    name,
                    int(weights[name + ".bits"]),
                    weights[name + ".weight"],
                    weights[name + ".scale"],
                    trace[key],
                    trace[name + ".sx"],
                    trace[name + ".y"],
                )


def bonsai(root, gguf, m):
    sys.path[:0] = [str(root), str(root / "verification/benchmarks/systolic")]
    from stimuli import bonsai as captured

    from verification.benchmarks.validate_fp32_models import index_gguf

    ref = root / "artifacts/ml/runs/bonsai-block-20261118/reference"
    index = index_gguf(gguf)
    offset, tensors = index
    files = sorted((ref / f"m{m}").glob("*/activations.q8"))
    for (bits, x, w), file in zip(captured(ref, gguf, m, index), files, strict=True):
        name = file.parent.name
        (k, n), _, rel = tensors[f"blk.3.{name}.weight"]
        sx = (
            np.fromfile(file, np.uint8)
            .reshape(m, k // 32, 34)[:, :, :2]
            .copy()
            .view(np.float16)
        )
        sw = (
            np.memmap(gguf, np.uint8, "r", offset + rel, (n, k // 64, 18))[:, :, :2]
            .copy()
            .view(np.float16)
        )
        yield name, bits, w, sw, x, sx, None


def run(lib, params):
    name, w, sw, x, sx, m, n, k, bits, tk, is_text = params
    out = np.empty((m, n), np.float32)
    metrics = np.zeros(5, np.uint64)
    if lib.replay(
        w.ctypes.data,
        sw.ctypes.data,
        x.ctypes.data,
        sx.ctypes.data,
        m,
        n,
        k,
        bits,
        tk,
        int(not is_text),
        out.ctypes.data,
        metrics.ctypes.data,
    ):
        raise RuntimeError(name)
    return out.view("u4"), metrics.tolist()


def replay(args, label):
    is_text = label.startswith("bonsai")
    if is_text:
        data = bonsai(args.silicon, args.gguf, int(label.removeprefix("bonsai")))
    else:
        arm, _, clip = label.partition("-")
        data = speech(args.audio, arm, clip or "ls_dev_clean-203")
    rtl = library(args.variant / "rtl.so")
    cpu = library(args.cpu)
    counts = (ct.c_uint64 * 64).in_dll(rtl, "samples")
    count = 0
    start = time.time()
    with (args.variant / (label + ".jsonl")).open("x") as report:
        for name, bits, w, sw, x, sx, capture in data:
            w, sw, x, sx = map(np.ascontiguousarray, (w, sw, x, sx))
            m, k = x.shape
            n = len(w)
            assert w.shape == (n, k) and w.dtype == x.dtype == np.int8
            assert (
                sw.size == n * k // 64
                and sx.size == m * k // 32
                and sw.dtype == sx.dtype == np.float16
            )
            assert (
                bits in (2, 4)
                and m > 0
                and n > 0
                and n % 16 == 0
                and k > 0
                and k % 128 == 0
            )
            tk = 256 if not is_text and k == 256 else 128

            params = (name, w, sw, x, sx, m, n, k, bits, tk, is_text)
            ref, _ = run(cpu, params)
            if capture is not None:
                assert np.array_equal(ref, capture.view("u4")), name
            counts[:] = [0] * 64
            y, metrics = run(rtl, params)
            if not np.array_equal(y, ref):
                r, c = np.argwhere(y != ref)[0]
                raise RuntimeError(
                    f"{name} m={m} n={n} k={k} row={r} col={c} got={y[r, c]:08x} expected={ref[r, c]:08x} mismatches={np.sum(y != ref)}"
                )
            t = counts[:]
            assert sum(t[:32]) - metrics[0] in (0, 20)
            assert (
                1 <= metrics[4] <= args.max_banks
                and t[36] == t[45] + t[46]
                and t[41] == t[47] + t[48]
            )
            assert t[33] == m * k * n // 64 and t[47] == m * n
            item = {
                "name": name,
                "m": m,
                "n": n,
                "k": k,
                "tk": tk,
                "bits": bits,
                "stats": t,
            }
            item.update(zip(("cycles", "tiles", "written", "read", "banks"), metrics))
            if args.fingerprint:
                digest = hashlib.sha256()
                for tensor in (w, sw, x, sx, y):
                    digest.update(tensor)
                item["sha256"] = digest.hexdigest()
            print(json.dumps(item), file=report, flush=True)
            count += 1
    assert count == (7 if is_text else 160), count
    print(args.variant.name, label, count, round(time.time() - start, 2), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--fingerprint",
        action="store_true",
        help="Hash codes, scales and verified outputs",
    )
    p.add_argument("--max-banks", type=int, choices=[1, 2], default=1)
    p.add_argument("--audio", type=Path)
    p.add_argument("--gguf", type=Path)
    for key in ("variant", "silicon", "cpu"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("workloads", nargs="+")
    args = p.parse_args()
    if not __debug__:
        p.error("Use normal Python to keep assertions enabled")
    if any(label.startswith("bonsai") for label in args.workloads):
        ref = (
            args.silicon
            / "artifacts/ml/runs/bonsai-block-20261118/reference/replay.json"
        )
        if not args.gguf:
            p.error("Bonsai replay needs --gguf")
        with args.gguf.open("rb") as f:
            if (
                hashlib.file_digest(f, "sha256").hexdigest()
                != json.loads(ref.read_text())["model_sha256"]
            ):
                p.error("GGUF differs from the activation capture")
    for label in args.workloads:
        if label not in ("bonsai1", "bonsai8", "bonsai16") and (
            not args.audio
            or label.partition("-")[0] not in ("conv_int4", "ffn_int4")
            or Path(label).name != label
        ):
            p.error("Speech replay needs --audio and an arm or capture name")
        replay(args, label)
