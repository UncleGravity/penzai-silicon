# SPDX-License-Identifier: Apache-2.0
"""Execute a classifier package. The split graph defines quantization and every host operation."""
import csv
import hashlib
import json
from contextlib import nullcontext
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
import onnxruntime as ort
import soundfile as sf

from .device import NATIVE, Device, backends
from .experiments import conditions


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def audio(path):
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        data = f.read(3 * rate + 32 * max(1, (rate + 15999) // 16000),
                      dtype="float32", always_2d=True).mean(axis=1)
    if rate != 16000 and data.size:
        from scipy.signal import resample_poly
        g = gcd(rate, 16000)
        data = resample_poly(data, 16000 // g, rate // g)
    x = np.ascontiguousarray(data[None, :48000], dtype=np.float32)
    if x.size < 320 or not np.isfinite(x).all():
        raise ValueError(f"{path}: expected at least 20 ms of finite audio")
    return x


def session(path):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


@dataclass(frozen=True)
class Result:
    """One decision. Only RTL has measured cycles. Captures are untimed."""

    model: str
    backend: str
    action: str | None
    top_intent: str
    confidence: float
    gate_probability: float | None
    cycles: int | None
    sent: int
    received: int
    projections: int
    tiles: int
    repeat: int
    median_ms: float | None
    profile: dict | None
    capture: str | None

    @property
    def wire_bytes(self) -> int:
        return self.sent + self.received


class Model:
    @classmethod
    def load(cls, path: str | Path, *, backend: str = "onnx") -> "Model":
        """Load and validate the selected graph without opening a device."""
        return cls(Path(path).resolve(), backend)

    def __init__(self, path, backend):
        if backend != "onnx" and backend not in NATIVE:
            raise ValueError(f"Unsupported backend: {backend}")
        self.path = path
        self.backend = backend
        manifest = self.path / "package.json"
        self.digest = sha(manifest)
        meta = json.loads(manifest.read_text())
        # Older speech packages predate the explicit input declaration.
        inputs = meta.get("inputs", ["wav"])
        if inputs not in ([], ["wav"]):
            raise ValueError('Expected package inputs [] or ["wav"]')
        self.inputs = tuple(inputs)
        self.labels = meta["intents"]
        if (not isinstance(self.labels, list) or not self.labels
                or any(not isinstance(label, str) or not label.strip() for label in self.labels)
                or len(set(self.labels)) != len(self.labels) or "unrelated" in self.labels):
            raise ValueError("Expected unique intent labels distinct from unrelated")
        self.gated = meta["policy"]["kind"] == "gate"
        self.arch = meta.get("model_metadata", {}).get("architecture", path.name)
        self.count = meta.get("model_metadata", {}).get("native_ffns", 0)
        self.layers = {}
        self.split = backend != "onnx"
        if self.split and not self.count:
            raise ValueError(f"{path.name} has no Shohin projections. Use backend 'onnx'")
        required = ["full.onnx"]
        if self.inputs:
            required.append("frontend.onnx")
        if self.split:
            required += ["native-ffns.npz", "host.onnx"]
        for name in required:
            if sha(self.path / name) != meta["artifacts"][name]:
                raise ValueError(f"Checksum mismatch for {name}")
        self.frontend = session(self.path / "frontend.onnx") if self.inputs else None
        self.graph = session(self.path / ("host.onnx" if self.split else "full.onnx"))
        if self.split:
            with np.load(self.path / "native-ffns.npz", allow_pickle=False) as data:
                for name in data["layer_names"].tolist():
                    w = data[f"{name}.codes_int8"]
                    if w.ndim != 2 or w.dtype != np.int8 or not w.size or w.min() < -1 or w.max() > 1:
                        raise ValueError(f"{name}: expected a ternary matrix")
                    self.layers[name] = w
            if len(self.layers) != self.count:
                raise ValueError("Split graph and weight manifest disagree")
        expected = ["mel", "lengths"] if self.inputs else []
        expected.extend(f"raw{i}" for i in range(len(self.layers)))
        if [p.name for p in self.graph.get_inputs()] != expected:
            raise ValueError("Graph inputs do not match the package")
        self.until_tap = ort.RunOptions()
        self.until_tap.only_execute_path_to_fetches = True
        self.outputs = [p.name for p in self.graph.get_outputs() if not p.name.startswith("a8_")]
        taps = [f"a8_{i}" for i in range(len(self.layers))]
        if ([p.name for p in self.graph.get_outputs()] != self.outputs + taps
                or not {"probs", "gate_probability", "action"} <= set(self.outputs)):
            raise ValueError("Unsupported graph output ports")

    def _input(self, path):
        if self.inputs and path is None:
            raise ValueError(f"{self.path.name} requires a WAV input")
        if not self.inputs and path is not None:
            raise ValueError(f"{self.path.name} takes no input")
        return audio(path) if self.inputs else None

    def _features(self, wave):
        feeds = {}
        if self.frontend is not None:
            mel, lengths = self.frontend.run(["mel/features", "mel/features_lens"], {"audio": wave})
            feeds = {"mel": np.ascontiguousarray(mel.transpose(0, 2, 1)), "lengths": lengths}
        # ORT validates every input even when fetching only an earlier tap.
        # Use one placeholder row only for a symbolic frame dimension.
        for port, w in zip(self.graph.get_inputs()[len(feeds):], self.layers.values(), strict=True):
            rows = port.shape[1]
            feeds[port.name] = np.zeros((1, rows if isinstance(rows, int) else 1, len(w)), np.int32)
        return feeds

    def inspect(self, path=None, *, layers=False):
        """Estimate tile and traffic counts for a concrete input when available."""
        feeds = None
        if path is not None or not self.inputs:
            wave = self._input(path)
            if self.layers:
                feeds = self._features(wave)
        info = dict(model=self.path.name, architecture=self.arch, intents=self.labels, backend=self.backend,
                    native_projections=self.count, selected_projections=len(self.layers),
                    inputs=list(self.inputs), package_sha256=self.digest)
        if self.layers:
            notes = [dict(name=name, n=n, k=k, padded_k=k + (-k % 64))
                     for name, (n, k) in ((s, w.shape) for s, w in self.layers.items())]
            info["activation"] = "INT8 per row, FP16 scale, ties to even"
            info["weights"] = "ternary Q2"
            if layers:
                info["layers"] = notes
            if feeds is not None:
                # A host operation can change the row count between projections.
                # Give later symbolic taps the correct shapes without running the chip.
                raw_ports = self.graph.get_inputs()[-len(notes):]
                for i, (port, note) in enumerate(zip(raw_ports, notes, strict=True)):
                    rows = port.shape[1]
                    if not isinstance(rows, int):
                        x, = self.graph.run([f"a8_{i}"], feeds, self.until_tap)
                        rows = x.shape[1]
                        feeds[port.name] = np.zeros((1, rows, note["n"]), np.int32)
                    note["m"] = rows
                info["frames"] = notes[0]["m"]
                info["padded_products"] = sum(a["m"] * a["n"] * (a["padded_k"] - a["k"]) for a in notes)
                info["products"] = sum(a["m"] * a["n"] * a["k"] for a in notes)
                # The schedule is data independent. Sample each shape once with
                # the actual CPU tiler rather than duplicating its packing rules.
                if "ref" in backends():
                    cache = {}
                    with Device("ref") as dev:
                        for w, note in zip(self.layers.values(), notes, strict=True):
                            shape = (note["m"], *w.shape)
                            if shape not in cache:
                                x = np.zeros((1, note["m"], w.shape[1]), dtype=np.int8)
                                cache[shape] = dev.project(x, w)[1]
                            stats = cache[shape]
                            note.update(tiles=stats["tiles"], wire_bytes=stats["sent"]+stats["received"])
                    info["estimated_tiles"] = sum(a["tiles"] for a in notes)
                    info["estimated_wire_bytes"] = sum(a["wire_bytes"] for a in notes)
        return info

    def _predict(self, wave, device, capture=False):
        start = perf_counter()
        feeds = self._features(wave)
        frontend = perf_counter()
        calls, tensors = [], {}
        # Each raw result becomes an input to all subsequent operations. The ONNX
        # export provides taps, so no activation is taken from the reference model.
        for i, (name, w) in enumerate(self.layers.items()):
            x, = self.graph.run([f"a8_{i}"], feeds, self.until_tap)
            before = perf_counter()
            y, stats, tx, rx = device.project(x, w)
            elapsed = (perf_counter() - before) * 1000
            calls.append(dict(name=name, m=x.shape[1], n=w.shape[0], k=w.shape[1], wall_ms=elapsed, **stats))
            feeds[f"raw{i}"] = y
            if capture:
                tensors.update({f"x{i}": x, f"y{i}": y, f"tx{i}": np.frombuffer(tx, np.uint8),
                                f"rx{i}": np.frombuffer(rx, np.uint8)})
        outputs = dict(zip(self.outputs, self.graph.run(self.outputs, feeds), strict=True))
        end = perf_counter()
        probs = outputs["probs"]
        if probs.shape != (1, len(self.labels)) or not all(np.isfinite(v).all() for v in outputs.values()):
            raise ValueError("Invalid classifier outputs")
        top, action = int(probs[0].argmax()), outputs["action"].item()
        if action not in (top, len(self.labels)):
            raise ValueError(f"Unexpected action index {action}")
        decision = dict(action=self.labels[top] if action == top else None, top_intent=self.labels[top],
                        confidence=float(probs[0, top]),
                        gate_probability=float(outputs["gate_probability"].item()) if self.gated else None)
        if capture:
            tensors.update(outputs)
            if wave is not None:
                tensors["waveform"] = wave
        timings = dict(wall_ms=(end-start)*1000, frontend_ms=(frontend-start)*1000,
                       host_graph_ms=(end-frontend)*1000 - sum(c["wall_ms"] for c in calls),
                       host_tensor_bytes=sum(t.nbytes for name, t in feeds.items() if name.startswith("raw")))
        return decision, timings, calls, tensors

    def run(self, path: str | Path | None = None, *, warmup=0, repeat=1, profile=False, capture=None) -> Result:
        """Classify once, optionally collecting a profile or an untimed Accord recording."""
        if repeat < 1 or warmup < 0:
            raise ValueError("repeat must be positive and warmup nonnegative")
        if capture is not None:
            capture = Path(capture)
            if repeat != 1 or warmup or profile:
                raise ValueError("Capture a single execution without a warmup or profile")
            if capture.exists():
                raise ValueError(f"Capture already exists: {capture}")
        wave = self._input(path)
        runs = []
        with _engine(self.backend, capture is not None) as dev:
            endpoint = None
            if dev is not None and (profile or capture is not None):
                endpoint = {**dev.identity(), **conditions(self.backend), "format": "q2"}
            for _ in range(warmup):
                self._predict(wave, dev)
            for _ in range(repeat):
                decision, times, calls, tensors = self._predict(wave, dev, capture is not None)
                if runs and decision != runs[0][0]:
                    raise ValueError("Decision changed between repeats")
                runs.append((decision, times, calls))

        # Report counters from the actual sample closest to the median.
        wall = median(t["wall_ms"] for _, t, _ in runs)
        decision, times, calls = min(runs, key=lambda r: abs(r[1]["wall_ms"] - wall))
        if capture is not None:
            # Capturing wire traffic changes host timings. Keep counters only.
            calls = [{k: v for k, v in call.items() if not k.endswith("_ms")} for call in calls]
            source = Path(path).resolve() if path is not None else None
            meta = dict(schema="shohin.run.v1", model=str(self.path), model_sha256=self.digest,
                        input=str(source) if source else None, input_sha256=sha(source) if source else None,
                        backend=self.backend,
                        runtime={"onnxruntime": ort.__version__, "numpy": np.__version__},
                        endpoint=endpoint, projections=calls, result=decision)
            capture.mkdir(parents=True, mode=0o700)
            np.savez(capture / "tensors.npz", **tensors)
            (capture / "manifest.json").write_text(json.dumps(meta, indent=2, allow_nan=False) + "\n")
        return Result(model=self.path.name, backend=self.backend, **decision, repeat=repeat,
                      median_ms=wall if capture is None else None, capture=str(capture) if capture else None,
                      projections=len(calls), tiles=sum(c["tiles"] for c in calls),
                      sent=sum(c["sent"] for c in calls), received=sum(c["received"] for c in calls),
                      cycles=sum(c["cycles"] for c in calls) if self.backend == "rtl" else None,
                      profile=dict(**times, endpoint=endpoint, projections=calls) if profile else None)


def _engine(backend, capture=False):
    return nullcontext(None) if backend == "onnx" else Device(backend, capture=capture)


def evaluate(paths, dataset, *, backend="onnx", limit=None, output=None):
    """Compare packages on a shared CSV of labeled WAVs, including unrelated clips."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    dataset = Path(dataset)
    output = Path(output) if output is not None else None
    models = [Model.load(path, backend=backend) for path in paths]
    if not models or any(not model.inputs for model in models):
        raise ValueError("Evaluation requires at least one WAV model")
    if any(model.labels != models[0].labels for model in models):
        raise ValueError("Models must have identical intent labels and order")
    if output and output.exists():
        raise ValueError(f"Report already exists: {output}")
    with dataset.open(newline="") as stream:
        rows = list(csv.DictReader(stream))[:limit]
    if (not rows or any(not (row.get("id") or "").strip() for row in rows)
            or len({row["id"] for row in rows}) != len(rows)):
        raise ValueError("Expected a nonempty manifest with unique ids")
    for row in rows:
        if not row.get("wav") or row.get("label") not in [*models[0].labels, "unrelated"]:
            raise ValueError(f"Expected a WAV and a known label for {row['id']}")
        path = dataset.parent / row["wav"]
        if not path.is_file():
            raise FileNotFoundError(path)
        if row.get("sha256") and sha(path) != row["sha256"]:
            raise ValueError(f"Clip checksum mismatch: {row['id']}")
    counts = [dict(correct=0, wrong=0, rejected=0, false_triggers=0) for _ in models]
    results = []
    with _engine(backend) as dev:
        for row in rows:
            path = dataset.parent / row["wav"]
            label = row["label"]
            wave = audio(path)
            decisions = []
            for model, score in zip(models, counts, strict=True):
                decision = model._predict(wave, dev)[0]
                action = decision["action"]
                if label == "unrelated":
                    score["false_triggers"] += int(action is not None)
                elif action is None:
                    score["rejected"] += 1
                else:
                    score["correct" if action == label else "wrong"] += 1
                decisions.append(decision)
            results.append(dict(id=row["id"], label=label, decisions=decisions))
    unrelated = sum(r["label"] == "unrelated" for r in rows)
    summary = [dict(model=str(m.path), package_sha256=m.digest, known=len(rows)-unrelated, unrelated=unrelated,
                    **s) for m, s in zip(models, counts, strict=True)]
    report = dict(backend=backend, summary=summary, clips=results)
    if output:
        with output.open("x") as f:
            json.dump(report, f, indent=2, allow_nan=False)
    return report
