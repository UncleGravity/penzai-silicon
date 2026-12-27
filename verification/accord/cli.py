# SPDX-License-Identifier: Apache-2.0
"""Check a recorded inference or locate differences between two recordings."""
import argparse
import json
from itertools import islice
from pathlib import Path
import sys

import numpy as np

from .core.trace import difference


class Run:
    def __init__(self, folder):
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


def diff(a, b):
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


def main():
    parser = argparse.ArgumentParser(prog="accord", description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    check = commands.add_parser("check", help="validate inference against the model, input and wire contract")
    check.add_argument("run", type=Path)
    check.add_argument("--model", type=Path, help="relocated model directory")
    check.add_argument("--input", type=Path, help="relocated WAV")
    check.add_argument("--rtl", action="store_true", help="also replay projections against Shohin RTL")
    compare = commands.add_parser("diff", help="compare common checkpoints, ignoring performance counters")
    compare.add_argument("a", type=Path)
    compare.add_argument("b", type=Path)
    compare.add_argument("--all", action="store_true", help="first difference in each changed tensor")
    for sub in (check, compare):
        sub.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "check":
            from .host.offline import verify
            run = Run(args.run)
            if run.bench:
                raise ValueError("Kernel captures have no model or input evidence. Use accord diff or capture shohin run")
            report = verify(run, args.model, args.input, args.rtl)
            text = f"Passed ({report['backend']}, {report['projections']} projections) · " + ", ".join(report["checks"])
        else:
            a, b = Run(args.a), Run(args.b)
            deltas = diff(a, b)
            changed = list(deltas) if args.all else list(islice(deltas, 1))
            scope = ("TX and FP32 output bits" if a.bench else
                     "outputs and projections" if a.calls and b.calls else "outputs only")
            report = dict(status="different" if changed else "passed", compared=scope, differences=changed)
            text = "\n".join(changed) if changed else f"Matched ({scope})"
    except (Exception, SystemExit) as exc:
        text = f"Check failed: {exc}"
        report = dict(status="failed", error=str(exc))
    ok = report["status"] == "passed"
    print(json.dumps(report) if args.json else text, file=sys.stdout if args.json or ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
