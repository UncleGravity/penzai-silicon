"""Run the two frozen audio classifiers on a WAV or a labeled manifest."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path

from .assets import DEFAULT_MODEL_ROOT
from .inference import IntentModel, read_wav

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REPORTS = ROOT / "build/ml/audio-intent"
PACKAGES = {"teacher": "teacher", "ternary": "original-native"}


def read_manifest(path, intents):
    clips = []
    ids = set()
    files = set()
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"id", "wav", "label"}.issubset(reader.fieldnames or ()):
            raise ValueError(f"{path}: CSV must have id,wav,label columns")
        for row in reader:
            clip_id, wav, label = (row[key].strip() if row[key] else "" for key in ("id", "wav", "label"))
            source = (path.parent / wav).resolve()
            if not clip_id or clip_id in ids or not wav or source in files:
                raise ValueError(f"{path}:{reader.line_num}: empty or duplicate id/wav")
            if label != "unrelated" and label not in intents:
                raise ValueError(f"{path}:{reader.line_num}: unknown label {label!r}")
            with source.open("rb") as audio:
                digest = hashlib.file_digest(audio, "sha256").hexdigest()
            if row.get("sha256") and digest != row["sha256"]:
                raise ValueError(f"{path}:{reader.line_num}: WAV checksum mismatch for {clip_id}")
            ids.add(clip_id)
            files.add(source)
            clips.append(({**row, "id": clip_id, "wav": wav, "label": label, "sha256": digest}, source))
    if not clips:
        raise ValueError(f"{path}: manifest is empty")
    return clips


def score(rows, model):
    counts = dict(known=0, correct=0, wrong=0, rejected=0, unrelated=0, false_triggers=0)
    for row in rows:
        action = row[model]["action"]
        if row["label"] == "unrelated":
            counts["unrelated"] += 1
            counts["false_triggers"] += action is not None
        else:
            counts["known"] += 1
            if action is None:
                counts["rejected"] += 1
            elif action == row["label"]:
                counts["correct"] += 1
            else:
                counts["wrong"] += 1
    return counts


def fraction(count, total):
    return f"{count}/{total} ({count / total:.1%})" if total else "n/a"


def compare(args, models):
    manifest = args.manifest or HERE / "data" / ("smoke.csv" if args.smoke else "dev.csv")
    clips = read_manifest(manifest, models["teacher"].intents)
    if models["teacher"].intents != models["ternary"].intents:
        raise ValueError("The two packages must use the same intent labels and order")
    rows = []
    for row, path in clips:
        wave = read_wav(path)
        for name, model in models.items():
            result = model.predict(wave)
            row[name] = result
            if args.smoke:
                expected = row[f"expected_{name}"]
                if (result["action"] or "no_action") != expected:
                    raise ValueError(f"{row['id']}: {name} returned {result['action']!r}, expected {expected}")
        rows.append(row)

    summary = {name: score(rows, name) for name in models}
    print(f"{manifest.name} · {len(rows)} clips · CPU")
    print(f"{'Model':<10}{'Correct known':<19}{'Wrong known':<14}{'Rejected known':<18}False triggers on unrelated")
    for name, s in summary.items():
        print(f"{name:<10}{fraction(s['correct'], s['known']):<19}{s['wrong']:<14}{s['rejected']:<18}"
              f"{fraction(s['false_triggers'], s['unrelated'])}")

    shown = []
    for row in rows:
        actions = [row[name]["action"] for name in models]
        false_trigger = row["label"] == "unrelated" and any(actions)
        if args.smoke or len(set(actions)) > 1 or false_trigger:
            shown.append(row)
    if shown:
        print("\n" + ("Smoke decisions" if args.smoke else "Disagreements and false triggers"))
        for row in shown:
            actions = "  ".join(f"{name}={row[name]['action'] or 'no action'}" for name in models)
            print(f"  {row['id']}  expected={row['label']}  {actions}")

    now = datetime.now(timezone.utc)
    output = args.output or REPORTS / (now.strftime("%Y%m%dT%H%M%S.%fZ") + ".json")
    report = {
        "created_utc": now.isoformat(),
        "runtime": {k: version(k) for k in ("onnxruntime", "numpy", "scipy", "soundfile")},
        "source_sha256": {source.name: hashlib.sha256(source.read_bytes()).hexdigest()
                          for source in (HERE / "__main__.py", HERE / "inference.py", HERE / "assets.py", ROOT / "uv.lock")},
        "manifest": manifest.name, "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "models": {name: {"package": PACKAGES[name], "package_sha256": m.package_sha256,
                          "policy": m.policy} for name, m in models.items()},
        "summary": summary, "clips": rows,
    }
    contents = json.dumps(report, indent=2, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as f:
        f.write(contents)
    print(f"Report: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-root", type=Path, default=DEFAULT_MODEL_ROOT,
                        help="Directory containing the teacher and original-native packages")
    sub = parser.add_subparsers(dest="command", required=True)
    predict = sub.add_parser("predict", help="Classify a WAV, including the no-action decision")
    predict.add_argument("wav", type=Path)
    predict.add_argument("--model", choices=["both", *PACKAGES], default="both")
    evaluation = sub.add_parser("compare", help="Evaluate both models on the same labeled WAVs")
    data = evaluation.add_mutually_exclusive_group()
    data.add_argument("--manifest", type=Path, help="Custom CSV (default: Fish development clips)")
    data.add_argument("--smoke", action="store_true", help="Check three clips against their expected actions")
    evaluation.add_argument("--output", type=Path, help="Write a new JSON report to this path")
    args = parser.parse_args()
    try:
        names = PACKAGES if getattr(args, "model", "both") == "both" else [args.model]
        models = {name: IntentModel(args.model_root / PACKAGES[name]) for name in names}
        if args.command == "compare":
            compare(args, models)
        else:
            wave = read_wav(args.wav)
            for name, model in models.items():
                result = model.predict(wave)
                gate = result["gate_probability"]
                detail = "" if gate is None else f", gate {gate:.1%}"
                print(f"{name}: {result['action'] or 'no action'} "
                      f"(top intent {result['top_intent']}, confidence {result['confidence']:.1%}{detail})")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"audio-intent: {exc}\n")


if __name__ == "__main__":
    main()
