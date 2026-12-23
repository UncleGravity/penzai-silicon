# SPDX-License-Identifier: Apache-2.0
"""Check all 44 ternary projections in a local speech package on recorded inputs."""
import argparse
import csv

import numpy as np

from verification.accord import OUT
from verification.accord.core.quantization import quantize_rows
from verification.accord.penzai.capture import build_host, pair
from verification.accord.shohin.schedule import prepare_schedule, schedule
from verification.benchmarks.audio_intent.assets import DEFAULT_MODEL_ROOT
from verification.benchmarks.audio_intent.inference import IntentModel, cpu_session


def empty_inputs(host):
    # Unused slots broadcast one dummy row until their actual projection is ready.
    return {port.name: np.zeros((1, 1, port.shape[2]), dtype=np.int32) for port in host.get_inputs()[2:]}


def projection(capture, x, w):
    if x.dtype != np.int8 or x.shape[0] != 1 or w.dtype != np.int8 or not np.all(np.abs(w.astype(int)) <= 1):
        raise ValueError("Expected a single INT8 batch and ternary weights")
    m, k = x.shape[1:]
    n = w.shape[0]
    pad = -k % 64
    # With unit scales, the INT8 × ternary sums are exactly representable
    # in FP32. Supply this integer answer to the two transports and only
    # feed it into the next layer after both return the same values.
    y = x.astype(np.int32) @ w.astype(np.int32).T
    data = (np.pad(w, ((0, 0), (0, pad))).tobytes() +
            np.pad(x[0], ((0, 0), (0, pad))).tobytes() + y.astype("<i4").tobytes())
    r = pair(capture, "seq", ("raw", n, k + pad, m), tensors=data)
    return y, r


def check_saved(capture, fixtures, i, j, w, x, y, replay):
    """Feed the archived activation bytes to the same integer kernel, without changing live inference."""
    saved = fixtures[f"{i}.a8_{j}"]
    changed = np.count_nonzero(saved != x)
    if changed:
        y, other = projection(capture, saved, w)
        if other != replay:
            raise ValueError("Changing only input bytes changed the raw projection schedule or cost")
    np.testing.assert_array_equal(y, fixtures[f"{i}.raw{j}"], strict=True)
    return changed


def rounding_probe(path):
    """Expose both inputs of the division before each INT8 Round in memory."""
    try:
        import onnx
    except ImportError:
        raise SystemExit("--check-rounding requires the optional onnx package") from None
    model = onnx.load(path)
    sources = {out: node for node in model.graph.node for out in node.output}
    for j in range(44):
        port = f"a8_{j}"
        for op in ("Cast", "Clip", "Round", "Div"):
            node = sources[port]
            if node.op_type != op:
                raise ValueError(f"Expected {op} at {port}")
            port = node.input[0]
        for name in node.input:
            model.graph.output.append(onnx.helper.make_tensor_value_info(name, onnx.TensorProto.FLOAT, None))
    return cpu_session(model.SerializeToString())


def check_rounding(probe, feeds, result, outputs, names, archive, clip):
    # A new observable tensor can change ONNX graph optimization. Only
    # interpret the probe if all codes and the final decision still agree.
    taps = [port.name for port in probe.get_outputs()[-2 * len(names):]]
    observed = probe.run(outputs + taps, feeds)
    for before, after in zip(result, observed[:len(outputs)], strict=True):
        np.testing.assert_array_equal(before, after, strict=True, err_msg="Probe changed inference")
    inputs = observed[len(outputs):]
    first_change = None
    for j, name in enumerate(names):
        x, actual_scale = inputs[2*j:2*j+2]
        scale, codes = quantize_rows(x)
        np.testing.assert_array_equal(actual_scale, scale, strict=True, err_msg=f"{name} FP16 row scale")
        np.testing.assert_array_equal(result[-len(names) + j], codes, strict=True, err_msg=f"{name} INT8 codes")
        if archive is not None and first_change is None:
            saved = archive[f"{clip}.a8_{j}"]
            if np.any(codes != saved):
                batch, row, col = np.argwhere(codes != saved)[0]
                idx = (batch, row, col)
                value = x[idx] / scale[batch, row, 0]
                first_change = (f"{name} row {row} column {col}, live {value:.9g} → "
                                f"{codes[idx]}, archived {saved[idx]}")
    if first_change:
        print(f"First INT8 difference at {first_change}")
    print(f"Verified row scales and INT8 rounding for {len(names)} projections")


def replay(model, clips, capture, *, held_out=False, rounding=False):
    package = DEFAULT_MODEL_ROOT / f"{model}-native"
    folder = OUT / "speech" / model
    if held_out:
        folder /= "test"
    archive = "test-cohort.npz" if held_out else "fixtures.npz"
    folder.mkdir(parents=True, exist_ok=True)
    baseline = IntentModel(package, extras=("host.onnx", archive, "native-ffns.npz"))
    host = cpu_session(package / "host.onnx")
    probe = rounding_probe(package / "host.onnx") if rounding else None
    intents = [*baseline.intents, "no action"]
    drift = []
    with np.load(package / archive) as fixtures, np.load(package / "native-ffns.npz") as weights:
        names = weights["layer_names"]
        if len(names) != 44:
            raise ValueError("Expected 44 FFN projections")
        for i in clips:
            if f"audio{i}" not in fixtures:
                raise SystemExit(f"No clip {i} in {archive}")
            inputs = baseline.features(fixtures[f"audio{i}"])
            outputs = ["logits", "gate_probability", "action"]
            ref = baseline.classifier.run(outputs, inputs)
            feeds = inputs | empty_inputs(host)
            replays, rows, observed = [], [], []
            for j, name in enumerate(names):
                x, = host.run([f"a8_{j}"], feeds)
                observed.append(x)
                w = weights[f"{name}.codes_int8"]
                y, r = projection(capture, x, w)
                feeds[f"raw{j}"] = y
                # The evaluator measures the first pair and extrapolates to all 22.
                if j >= 2 and r != replays[j % 2]:
                    raise ValueError(f"{name}: projection schedule or cost differs from the first pair")
                replays.append(r)
                changed = None if held_out else check_saved(capture, fixtures, i, j, w, x, y, r)
                rows.append((name, x.shape[1], *w.shape, changed, r.cycles, r.wire_bytes))
            ports = outputs + [f"a8_{j}" for j in range(44)]
            result = host.run(ports, feeds)
            if probe:
                check_rounding(probe, feeds, result, ports, names, None if held_out else fixtures, i)
            for x, again in zip(observed, result[len(outputs):], strict=True):
                np.testing.assert_array_equal(x, again)
            for expected, actual in zip(ref, result[:len(outputs)], strict=True):
                if not np.isfinite(expected).all():
                    raise ValueError("Nonfinite classifier result")
                np.testing.assert_array_equal(expected, actual, strict=True)
            action = result[2].item()
            saved = fixtures["action"][i].item() if held_out else fixtures[f"{i}.action"].item()
            if not held_out:
                count = sum(row[4] for row in rows)
                first = next((row[0] for row in rows if row[4]), "none")
                print(f"clip {i}: archived sums exact, {count:,} changed activation bytes, first layer {first}")
            if action != saved:
                drift.append(f"clip {i}: recorded {intents[saved]}, full and split ONNX {intents[action]}")
            summary = schedule(str(folder.relative_to(OUT) / f"clip-{i}"), "".join(r.trace for r in replays))
            with (folder / f"clip-{i}.csv").open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["projection", "m", "n", "k", "changed_activation_bytes", "cycles", "wire_bytes"])
                writer.writerows(rows)
            print(f"{summary}, {intents[action]}, {sum(r[1]*r[2] for r in rows):,} exact sums, "
                  f"{sum(r[-2] for r in rows)/25000:.3f} ms, {sum(r[-1] for r in rows):,} bytes", flush=True)
    if drift:
        raise SystemExit("Model decision drift against saved fixtures:\n" + "\n".join(drift))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", choices=("fast", "original"), default="original")
    p.add_argument("--check-rounding", action="store_true", help="verify host row scales and codes (requires onnx)")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--test-index", type=int, action="append", help="repeat to replay held-out examples")
    source.add_argument("--clip", type=int, choices=range(3), action="append", help="default all three fixtures")
    args = p.parse_args()
    prepare_schedule()
    replay(args.model, args.test_index or args.clip or range(3), build_host() / "capture",
           held_out=bool(args.test_index), rounding=args.check_rounding)


if __name__ == "__main__":
    main()
