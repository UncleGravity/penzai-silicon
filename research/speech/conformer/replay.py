# SPDX-License-Identifier: Apache-2.0
"""Check all 44 ternary projections in a local speech package on recorded inputs."""
import argparse
import csv
from pathlib import Path
from typing import NamedTuple

import numpy as np

from verification.accord import OUT
from verification.accord.core.quantization import quantize_rows
from verification.accord.core.trace import Replay
from verification.accord.host.capture import build_host
from verification.accord.host.capture import raw_projection as projection
from verification.accord.shohin.schedule import prepare_schedule, schedule
from verification.accord.host.inputs import cpu_session

from .exports import IntentModel


class Call(NamedTuple):
    name: str
    x: np.ndarray
    w: np.ndarray
    y: np.ndarray
    replay: Replay


def empty_inputs(host):
    # Unused slots broadcast one dummy row until their actual projection is ready.
    return {port.name: np.zeros((1, 1, port.shape[2]), dtype=np.int32) for port in host.get_inputs()[2:]}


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


def check_rounding(blocks, names, archive, clip):
    first_change = None
    for j, name in enumerate(names):
        block = blocks[j // 2]
        stage = j % 2 + 1
        x = block["norm" if stage == 1 else "hidden"]
        actual_scale = block[f"sx{stage}"]
        scale, codes = quantize_rows(x)
        np.testing.assert_array_equal(actual_scale, scale, strict=True, err_msg=f"{name} FP16 row scale")
        np.testing.assert_array_equal(block[f"codes{stage}"], codes, strict=True, err_msg=f"{name} INT8 codes")
        if archive is not None and first_change is None:
            saved = archive[f"{clip}.a8_{j}"][0]
            if np.any(codes != saved):
                row, col = np.argwhere(codes != saved)[0]
                value = x[row, col] / scale[row, 0]
                first_change = (f"{name} row {row} column {col}, live {value:.9g} → "
                                f"{codes[row, col]}, archived {saved[row, col]}")
    if first_change:
        print(f"First INT8 difference at {first_change}")
    print(f"Verified row scales and INT8 rounding for {len(names)} projections")


def replay(package, clips, capture, *, held_out=False, rounding=False, graph=False):
    folder = OUT / "speech" / package.name
    if held_out:
        folder /= "test"
    archive = "test-cohort.npz" if held_out else "fixtures.npz"
    folder.mkdir(parents=True, exist_ok=True)
    baseline = IntentModel(package, extras=("host.onnx", archive, "native-ffns.npz"))
    host = cpu_session(package / "host.onnx")
    outputs = [port.name for port in baseline.classifier.get_outputs()]
    if [port.name for port in host.get_outputs()] != outputs + [f"a8_{j}" for j in range(44)]:
        raise ValueError("Unexpected split graph outputs")
    if graph or rounding:
        from . import ffn
        split_probe = ffn.Probe(package / "host.onnx", split=True)
        if graph:
            full_probe = ffn.Probe(package / "full.onnx", split=False)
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
            ref = baseline.classifier.run(None, inputs)
            feeds = inputs | empty_inputs(host)
            calls, rows = [], []
            for j, name in enumerate(names):
                x, = host.run([f"a8_{j}"], feeds)
                w = weights[f"{name}.codes_int8"]
                y, r = projection(capture, x, w)
                feeds[f"raw{j}"] = y
                # The evaluator measures the first pair and extrapolates to all 22.
                if j >= 2 and r != calls[j % 2].replay:
                    raise ValueError(f"{name}: projection schedule or cost differs from the first pair")
                calls.append(Call(name, x, w, y, r))
                changed = None if held_out else check_saved(capture, fixtures, i, j, w, x, y, r)
                rows.append((name, x.shape[1], *w.shape, changed, r.cycles, r.wire_bytes))
            result = host.run(None, feeds)
            for call, again in zip(calls, result[len(outputs):], strict=True):
                np.testing.assert_array_equal(call.x, again, strict=True)
            for name, expected, actual in zip(outputs, ref, result[:len(outputs)], strict=True):
                if not np.isfinite(expected).all():
                    raise ValueError(f"Nonfinite classifier output {name}")
                np.testing.assert_array_equal(expected, actual, strict=True, err_msg=name)
            action = result[outputs.index("action")].item()
            saved = fixtures["action"][i].item() if held_out else fixtures[f"{i}.action"].item()
            if not held_out:
                count = sum(row[4] for row in rows)
                first = next((row[0] for row in rows if row[4]), "none")
                print(f"clip {i}: archived sums exact, {count:,} changed activation bytes, first layer {first}")
            if action != saved:
                drift.append(f"clip {i}: recorded {intents[saved]}, full and split ONNX {intents[action]}")
            summary = schedule(str(folder.relative_to(OUT) / f"clip-{i}"), "".join(c.replay.trace for c in calls))
            if rounding or graph:
                blocks = split_probe.run(feeds, result)
                if rounding:
                    check_rounding(blocks, names, None if held_out else fixtures, i)
                if graph:
                    ffn.verify(folder / f"clip-{i}", full_probe.run(inputs, ref), blocks, weights, calls)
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
    p.add_argument("package", type=Path, help="Path to original-native or fast-native")
    p.add_argument("--check-rounding", action="store_true", help="verify host row scales and codes (requires onnx)")
    p.add_argument("--graph", action="store_true", help="check full residual FFNs and storage plans (requires onnx)")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--test-index", type=int, action="append", help="repeat to replay held-out examples")
    source.add_argument("--clip", type=int, choices=range(3), action="append", help="default all three fixtures")
    args = p.parse_args()
    if args.package.name not in ("fast-native", "original-native") or not args.package.is_dir():
        p.error("Point to an existing original-native or fast-native study package")
    prepare_schedule()
    replay(args.package, args.test_index or args.clip or range(3), build_host() / "capture",
           held_out=bool(args.test_index), rounding=args.check_rounding, graph=args.graph)


if __name__ == "__main__":
    main()
