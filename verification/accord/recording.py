# SPDX-License-Identifier: Apache-2.0
"""Read captures from the runtime or kernel benchmarks. Never open a device."""
from itertools import islice
import json
from pathlib import Path

import numpy as np

from .core.trace import difference


class Run:
    def __init__(self, folder):
        folder = Path(folder)
        self.meta = json.loads((folder / "manifest.json").read_text())
        self.bench = self.meta["schema"] in ("shohin.bench.v1", "penzai.bench.v1")
        if self.bench:
            m = self.meta
            n = m["m"] * m["n"] if m["kernel"] == "matmul" else m["frames"] * m["width"]
            self.tx = np.fromfile(folder / "tx.bin", np.uint8)
            self.output = np.frombuffer((folder / "output.f32").read_bytes(), "<u4")
            size = self.tx.size, (folder / "rx.bin").stat().st_size, self.output.size
            if size != (m["sent"], m["received"], n):
                raise ValueError("Incomplete benchmark capture")
            return
        self.calls = self.meta["projections"]
        self.backend = self.meta["backend"]
        # Preserve pre-split recordings without propagating old backend names.
        if self.meta["schema"] == "penzai.run.v1":
            self.backend = {"cpu": "onnx", "cpu-ref": "ref", "asic-sim": "rtl", "asic": "chip"}[self.backend]
        if (self.meta["schema"] not in ("shohin.run.v1", "penzai.run.v1") or
                self.backend not in ("onnx", "ref", "rtl", "chip") or
                (self.backend == "onnx") != (len(self.calls) == 0)):
            raise ValueError(f"{folder}: unsupported capture or missing projections")
        with np.load(folder / "tensors.npz", allow_pickle=False) as data:
            self.tensors = dict(data)
        keys = [f"{key}{i}" for i in range(len(self.calls)) for key in ("x", "y", "tx", "rx")]
        required = {"action", "probs", "gate_probability", *keys}
        has_input = self.meta["input"] is not None
        if has_input != (self.meta["input_sha256"] is not None) or has_input != ("waveform" in self.tensors):
            raise ValueError(f"{folder}: inconsistent input evidence")
        if missing := required - self.tensors.keys():
            raise ValueError(f"{folder}: missing tensors {sorted(missing)}")
        self.outputs = self.tensors.keys() - {"waveform", *keys}


def differences(a, b):
    if a.bench != b.bench:
        raise ValueError("Cannot compare a kernel benchmark with inference")
    if a.bench:
        for key in ("kernel", "m", "n", "k", "format", "width", "frames"):
            if a.meta.get(key) != b.meta.get(key):
                yield f"different benchmark {key}"
        for key in ("tx", "output"):
            if delta := difference(key, getattr(a, key), getattr(b, key)):
                yield delta
        return
    for key in ("model_sha256", "input_sha256"):
        if a.meta[key] != b.meta[key]:
            yield f"{key}: captures refer to different sources"
    if "waveform" in a.tensors and "waveform" in b.tensors:
        if delta := difference("waveform", a.tensors["waveform"], b.tensors["waveform"]):
            yield delta
    if a.calls and b.calls:
        if len(a.calls) != len(b.calls):
            yield "different projection counts"
        for i, (left, right) in enumerate(zip(a.calls, b.calls)):
            name = left["name"]
            if name != right["name"]:
                yield f"projection {i}: {name} vs {right['name']}"
            for key, label in (("x", "codes"), ("tx", "TX byte"), ("y", "sums"), ("rx", "RX byte")):
                field = key + str(i)
                if delta := difference(f"{name} {label}", a.tensors[field], b.tensors[field]):
                    yield delta
    if a.outputs != b.outputs:
        yield "different output ports"
    for key in sorted(a.outputs & b.outputs):
        if delta := difference(key, a.tensors[key], b.tensors[key]):
            yield delta
    if a.meta["result"] != b.meta["result"]:
        yield f"decision: {a.meta['result']} vs {b.meta['result']}"


def check(path, *, model=None, input=None, rtl=False):
    """Check one inference. Return completed and skipped checks or raise on failure."""
    run = Run(path)
    if run.bench:
        raise ValueError("Kernel captures have no model or input evidence. Use accord.diff or capture shohin run")
    try:
        from .host.offline import verify
    except ModuleNotFoundError as exc:
        raise RuntimeError(f"{exc}. Run Python with uv run --locked --extra export") from exc
    try:
        return verify(run, Path(model) if model is not None else None,
                      Path(input) if input is not None else None, rtl)
    except SystemExit as exc:
        # The proof and replay runners use SystemExit for failed subprocesses.
        raise RuntimeError(str(exc)) from exc


def diff(a, b, *, all=False):
    """Compare shared evidence and report the first difference, or one per tensor."""
    a, b = Run(a), Run(b)
    deltas = differences(a, b)
    changed = list(deltas) if all else list(islice(deltas, 1))
    skipped = dict.fromkeys(("model execution", "Lean schedule", "RTL replay",
                             "Lean graph proof", "host buffer lifetimes"), "comparison only")
    if a.bench:
        scope = "TX and FP32 output bits"
        skipped["RX bytes"] = "includes telemetry"
    elif a.calls and b.calls:
        scope = "outputs and projections"
    else:
        scope = "outputs only"
        skipped["projections"] = "no common projection recording"
    return dict(status="different" if changed else "passed", compared=scope,
                differences=changed, skipped=skipped)
