# SPDX-License-Identifier: Apache-2.0
"""Compare speech decisions and optional 25 MHz projection costs on matched audio."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import platform

import numpy as np
import onnxruntime as ort

from verification.accord import OUT
from verification.accord.host.capture import build_host
from verification.accord.shohin.schedule import prepare_schedule, schedule
from verification.benchmarks.audio_intent import speech
from verification.benchmarks.audio_intent.__main__ import HERE, read_manifest, score
from verification.benchmarks.audio_intent.assets import DEFAULT_MODEL_ROOT, PACKAGE_SHA256
from verification.benchmarks.audio_intent.inference import IntentModel, cpu_session, read_wav


def archived_board(folder, cohort):
    """Only compare historical KR260 CPU results from the same export and clip order."""
    audit = json.loads((folder / "kr260-cohort-audit.json").read_text())
    predictions = folder / "kr260-cohort-audit.predictions.npz"
    if (audit["package_sha256"] != PACKAGE_SHA256[folder.name] or
            hashlib.sha256(predictions.read_bytes()).hexdigest() != audit["predictions_sha256"]):
        raise ValueError(f"KR260 audit does not match {folder.name}")
    if (audit["backend"]["providers"] != ["CPUExecutionProvider"] or audit["machine"] != "aarch64"
            or audit["threads"] != 4 or audit["onnxruntime"] != "1.23.2"):
        raise ValueError("Unexpected archived execution settings")
    with np.load(predictions) as saved:
        for key in ("ids", "labels", "review_clean"):
            np.testing.assert_array_equal(cohort[key], saved[key])
        return saved["action"]


def clips(folder, intents, test, board):
    actions = (*intents, None)
    labels_by_id = (*intents, "unrelated")
    if not test:
        for row, path in read_manifest(HERE / "data/dev.csv", intents):
            yield {"id": row["id"], "label": row["label"]}, read_wav(path), {}
        return

    with np.load(folder / "test-cohort.npz") as f:
        ids, labels, saved, clean = (f[k] for k in ("ids", "labels", "action", "review_clean"))
        if len(ids) != len(set(ids)):
            raise ValueError("Repeated test recording")
        kr = archived_board(folder, f) if board else None
        for i, name in enumerate(ids):
            row = dict(id=str(name), label=labels_by_id[labels[i]], review_clean=bool(clean[i]))
            refs = {"saved": actions[saved[i]]}
            if board:
                refs["kr260"] = actions[kr[i]]
            yield row, f[f"audio{i}"], refs


def profile(folder, samples, capture):
    """Measure one actual expansion and contraction for each distinct encoder length."""
    host = cpu_session(folder / "host.onnx")
    with np.load(folder / "native-ffns.npz") as archive:
        weights = [archive[f"{name}.codes_int8"] for name in archive["layer_names"]]
    if len(weights) != 44 or any(w.dtype != np.int8 or w.shape != weights[i % 2].shape
                                 or w.min() < -1 or w.max() > 1 for i, w in enumerate(weights)):
        raise ValueError("Expected 22 pairs of ternary projections")
    costs, traces = {}, []
    for frames, inputs in sorted(samples.items()):
        feeds = inputs | speech.empty_inputs(host)
        cycles = wire = 0
        for i, w in enumerate(weights[:2]):
            x, = host.run([f"a8_{i}"], feeds)
            if x.shape != (1, frames, w.shape[1]):
                raise ValueError("Host activation disagrees with estimated encoder dimensions")
            feeds[f"raw{i}"], replay = speech.projection(capture, x, w)
            traces.append(replay.trace)
            cycles += replay.cycles
            wire += replay.wire_bytes
        # Unit scales, identical shapes and wait-first control make the schedule
        # independent of the activation values and ternary codes on this path.
        costs[frames] = dict(cycles=22 * cycles, wire_bytes=22 * wire)
    schedule(f"evaluate/{folder.name}", "".join(traces))
    return costs


def evaluate(name, args, capture, rows):
    folder = DEFAULT_MODEL_ROOT / name
    native = name.endswith("-native")
    extras = ["test-cohort.npz"] if args.test else []
    if capture and native:
        extras += ["host.onnx", "native-ffns.npz"]
    model = IntentModel(folder, extras=extras)
    other = IntentModel(folder, threads=args.check_threads) if args.check_threads else None
    meta = model.metadata["model_metadata"]
    if meta["native_ffns"] != (44 if native else 0):
        raise ValueError(f"Unexpected FFN count for {name}")
    stride = meta["encoder_stride"]
    samples = {}
    seen = 0
    first = not rows
    for index, (row, wave, refs) in enumerate(clips(folder, model.intents, args.test, args.kr260)):
        row["waveform_sha256"] = hashlib.sha256(wave.tobytes()).hexdigest()
        if first:
            rows.append(row.copy())
        if index >= len(rows) or any(rows[index][k] != v for k, v in row.items()):
            raise ValueError(f"Unmatched recording at index {index} in {name}")
        inputs = model.features(wave)
        frames = (inputs["mel"].shape[1] + stride - 1) // stride
        result = model.classify(inputs)
        if other:
            refs["thread_check"] = other.predict(wave)["action"]
        rows[index][name] = dict(**result, frames=frames, references=refs)
        if capture and native:
            samples.setdefault(frames, inputs)
        seen += 1
    if not seen or seen != len(rows):
        raise ValueError(f"Unmatched recording count in {name}")

    summary = score(rows, name)
    summary["policy"] = model.policy
    summary["native_projections"] = meta["native_ffns"]
    summary["disagreements"] = {
        key: sum(r[name]["action"] != r[name]["references"][key] for r in rows)
        for key in rows[0][name]["references"]
    }
    if samples:
        costs = profile(folder, samples, capture)
        for row in rows:
            row[name].update(costs[row[name]["frames"]])
        times = [r[name]["cycles"] / 25000 for r in rows]
        summary.update(rtl_pairs=len(samples), median_ms=float(np.median(times)),
                       p95_ms=float(np.percentile(times, 95)),
                       median_wire_bytes=float(np.median([r[name]["wire_bytes"] for r in rows])))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", choices=PACKAGE_SHA256, help="repeat to select models")
    parser.add_argument("--test", action="store_true", help="use the frozen synthetic test set instead of development")
    parser.add_argument("--kr260", action="store_true", help="include saved KR260 CPU decisions (requires --test)")
    parser.add_argument("--check-threads", type=int, help="compare decisions with this many CPU threads")
    parser.add_argument("--rtl", action="store_true", help="measure representative FFN costs with the runtime and RTL")
    args = parser.parse_args()
    if args.kr260 and not args.test:
        parser.error("--kr260 requires --test")
    if args.check_threads is not None and args.check_threads < 2:
        parser.error("--check-threads must be at least 2")
    names = list(dict.fromkeys(args.model or PACKAGE_SHA256))
    out = OUT / "evaluate"
    out.mkdir(parents=True, exist_ok=True)
    capture = None
    if args.rtl and any(name.endswith("-native") for name in names):
        prepare_schedule()
        capture = build_host() / "capture"
    rows, summary = [], {}
    split = "test" if args.test else "dev"
    print(f"{split} · ONNX Runtime {ort.__version__} · one CPU thread")
    if args.test:
        print("All synthetic recordings, including those flagged for review. Saved actions are from PyTorch.")
    if args.kr260:
        print("Archived KR260 results used CPU ONNX Runtime 1.23.2 with four threads.")
    print("Model             Correct     False triggers    FFN median     Wire MB   Disagreements vs this run")
    for name in names:
        s = summary[name] = evaluate(name, args, capture, rows)
        correct = f"{s['correct']}/{s['known']}"
        false = f"{s['false_triggers']}/{s['unrelated']}"
        ms = f"{s['median_ms']:.1f} ms" if "median_ms" in s else "—"
        mb = f"{s['median_wire_bytes']/1e6:.2f}" if "median_ms" in s else "—"
        changes = ", ".join(f"{key} {n}" for key, n in s["disagreements"].items())
        print(f"{name:17} {correct:11} {false:16} {ms:13} {mb:9} {changes}", flush=True)
    if args.test:
        print(f'{sum(not row["review_clean"] for row in rows)}/{len(rows)} recordings flagged for review.')
    if capture:
        print("FFN estimates cover 44 projections at 25 MHz. Host operations and FPGA delays are excluded.")
    now = datetime.now(timezone.utc)
    report = dict(split=split, created_utc=now.isoformat(), onnxruntime=ort.__version__, threads=1,
                  check_threads=args.check_threads, platform=platform.platform(), endpoint_hz=25000000 if capture else None,
                  packages={n: PACKAGE_SHA256[n] for n in names}, summary=summary, clips=rows)
    path = out / f"{split}-{now.strftime('%Y%m%dT%H%M%S.%fZ')}.json"
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(path)


if __name__ == "__main__":
    main()
