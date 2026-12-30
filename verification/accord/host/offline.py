# SPDX-License-Identifier: Apache-2.0
"""Validate a classifier recording offline. No deployed runtime or board access."""
import json
from pathlib import Path
import shutil

import numpy as np
import onnx

from .inputs import check_file, cpu_session, read_wav
from ..core.trace import difference
from ..core.quantization import quantize_rows
from ..shohin import schedule, wire
from ..shohin.wire import require


def equal(field, actual, expected):
    if reason := difference(field, actual, expected):
        raise ValueError(reason)


def execute(graph, feeds):
    session = cpu_session(graph)
    return dict(zip((p.name for p in session.get_outputs()), session.run(None, feeds), strict=True))


def full_dots(graph, feeds, ref, names):
    """Observe the operand and result of each offloaded MatMul in the unsplit model."""
    model = onnx.load_model_from_string(graph)
    sources = {key: node for node in model.graph.node for key in node.output}
    products = {n.name: n for n in model.graph.node if n.op_type == "MatMul" and n.name}
    taps = []
    for i, name in enumerate(names):
        # Conformer exports name the MatMul. The public example names the input code.
        path = "/" + name.removeprefix("encoder.").replace(".feed_forward", "/feed_forward").replace(".linear", "/linear")
        product = products.get(path + "/MatMul")
        if product is None:
            matches = [n for n in model.graph.node if n.op_type == "MatMul" and n.input[0] in sources
                       and sources[n.input[0]].op_type == "Cast" and sources[n.input[0]].input[0] == f"a8_{i}"]
            require(len(matches) == 1, f"Accord needs one full.onnx MatMul fed by Cast(a8_{i}) for {name}")
            product = matches[0]
        ports = (*product.input, *product.output)
        for port in ports:
            model.graph.output.append(onnx.helper.make_tensor_value_info(port, onnx.TensorProto.FLOAT, None))
        taps.append(ports)
    observed = execute(model.SerializeToString(), feeds)
    for key in ref:
        equal(f"observation changed {key}", observed[key], ref[key])
    return [tuple(observed[p] for p in ports) for ports in taps]


def observe(graph, feeds, count):
    """Expose FP32 values entering each row quantizer, then verify original outputs."""
    model = onnx.load_model_from_string(graph)
    source = {key: node for node in model.graph.node for key in node.output}
    taps = []
    for i in range(count):
        port = f"a8_{i}"
        for op in ("Cast", "Clip", "Round", "Div"):
            node = source.get(port)
            require(node is not None and node.op_type == op and not node.domain,
                    f"Accord needs {op} at {port} in the host.onnx quantizer for a8_{i}")
            port = node.input[0]
        taps.append(tuple(node.input))
    for port in dict.fromkeys(key for pair in taps for key in pair):
        model.graph.output.append(onnx.helper.make_tensor_value_info(port, onnx.TensorProto.FLOAT, None))
    observed = execute(model.SerializeToString(), feeds)
    for name, output in execute(graph, feeds).items():
        equal(f"observation changed {name}", observed[name], output)
    for i, (original, scale) in enumerate(taps):
        sx, codes = quantize_rows(observed[original])
        equal(f"projection {i} row scale", observed[scale], sx)
        equal(f"projection {i} activation", observed[f"a8_{i}"], codes)
    return observed


def projections(run, model, weights, feeds, ref, rtl):
    names = weights["layer_names"].tolist()
    require(names == [c["name"] for c in run.calls], "projection order differs from model")
    dots = full_dots((model / "full.onnx").read_bytes(), feeds, ref, names)
    feeds.update({f"raw{i}": run.tensors[f"y{i}"] for i in range(len(names))})
    observed = observe((model / "host.onnx").read_bytes(), feeds, len(names))
    if rtl:
        from .capture import build_host, raw_projection
        capture = build_host() / "capture"
    traces = []
    for i, name in enumerate(names):
        x, y, tx, rx = (run.tensors[f"{key}{i}"] for key in ("x", "y", "tx", "rx"))
        w = weights[name + ".codes_int8"]
        require(x.dtype == np.int8 and x.ndim == 3 and x.shape[0] == 1 and w.dtype == np.int8 and
                w.ndim == 2 and x.shape[2] == w.shape[1] and x.size and w.size and
                np.all((w >= -1) & (w <= 1)), f"{name}: expected INT8 × ternary")
        require(tx.dtype == rx.dtype == np.uint8 and tx.ndim == rx.ndim == 1, f"{name}: expected wire bytes")
        require(tuple(run.calls[i][key] for key in ("m", "n", "k")) == (x.shape[1], w.shape[0], w.shape[1]),
                f"{name}: recorded dimensions differ")
        full_x, full_w, full_y = dots[i]
        equal(name + " full graph activation", x.astype(np.float32), full_x)
        equal(name + " full graph weights", w.T.astype(np.float32), full_w)
        equal(name + " full graph sums", y.astype(np.float32), full_y)
        equal(name + " activation", x, observed[f"a8_{i}"])
        equal(name + " sums", y, x.astype(np.int32) @ w.astype(np.int32).T)
        try:
            trace = wire.check(x, w, y, tx.tobytes(), rx.tobytes(), run.calls[i])
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        traces.append(trace)
        if rtl:
            actual, replay = raw_projection(capture, x, w)
            equal(name + " RTL sums", actual, y)
            require(trace == replay.trace, f"{name}: RTL command schedule differs")
            if run.backend == "rtl":
                require(run.calls[i]["cycles"] == replay.cycles, f"{name}: RTL cycle count differs")
    for key in ref:
        equal("split graph " + key, observed[key], ref[key])
    return "".join(traces)


def verify(run, model_path, input_path, rtl):
    info = run.meta
    model = model_path or Path(info["model"])
    check_file(model / "package.json", info["model_sha256"])
    package = json.loads((model / "package.json").read_text())
    inputs = package.get("inputs", ["wav"])
    require(inputs in ([], ["wav"]), "unsupported input type")
    require(bool(inputs) == (info["input"] is not None), "capture and model inputs differ")
    files = ["full.onnx"]
    if inputs:
        files.append("frontend.onnx")
    if run.calls:
        files.extend(["host.onnx", "native-ffns.npz"])
    for file in files:
        check_file(model / file, package["artifacts"][file])
    checks = ["model hashes"]
    skipped = {"Lean graph proof": "no execution plan in capture", "host buffer lifetimes": "not recorded"}
    feeds = {}
    if inputs:
        audio = input_path or Path(info["input"])
        check_file(audio, info["input_sha256"])
        waveform = read_wav(audio)
        equal("waveform", run.tensors["waveform"], waveform)
        frontend = execute((model / "frontend.onnx").read_bytes(), {"audio": waveform})
        feeds = {"mel": np.ascontiguousarray(frontend["mel/features"].transpose(0, 2, 1)),
                 "lengths": frontend["mel/features_lens"]}
        checks.extend(["input hash", "waveform"])
    else:
        require(input_path is None, "this model takes no input")
        skipped["input hash"] = skipped["waveform"] = "model takes no input"
    ref = execute((model / "full.onnx").read_bytes(), feeds)
    require(run.outputs == ref.keys(), "output names differ from full graph")
    projection_checks = ["full MatMul operands", "row quantization", "integer sums", "V3 frames and schedule", "split graph"]
    if run.calls:
        require(len(run.calls) == package["model_metadata"]["native_ffns"], "incomplete projection list")
        with np.load(model / "native-ffns.npz", allow_pickle=False) as weights:
            trace = projections(run, model, weights, feeds, ref, rtl)
        checks.extend(projection_checks)
        if shutil.which("lean"):
            schedule.check_recording(trace)
            checks.append("Lean schedule")
        else:
            skipped["Lean schedule"] = "lean unavailable on PATH"
        if rtl:
            checks.append("RTL replay")
        else:
            skipped["RTL replay"] = "not requested"
    elif rtl:
        raise ValueError("CPU-only capture has no projections to replay")
    else:
        skipped.update(dict.fromkeys([*projection_checks, "Lean schedule", "RTL replay"], "no captured projections"))
    for key in ref:
        require(np.isfinite(ref[key]).all(), f"non-finite {key}")
        equal(key, run.tensors[key], ref[key])
    labels = package["intents"]
    top = int(ref["probs"][0].argmax())
    action = ref["action"].item()
    require(action in (top, len(labels)), "invalid classifier action")
    result = dict(action=labels[action] if action < len(labels) else None, top_intent=labels[top],
                  confidence=float(ref["probs"][0, top]),
                  gate_probability=float(ref["gate_probability"].item()) if package["policy"]["kind"] == "gate" else None)
    require(result == info["result"], "decision or probabilities differ from full graph")
    checks.extend(["full graph outputs", "decision"])
    return dict(status="passed", backend=run.backend, projections=len(run.calls), checks=checks, skipped=skipped)
