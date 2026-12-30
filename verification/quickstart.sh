#!/bin/sh
# Exercise the public examples from the repository root in the Accord shell.
set -eu
make runtime
demo=$(mktemp -d build/demo.XXXXXX)
python3 research/speech/explore.py > "$demo/sweep.csv"
python3 examples/quantization.py
uv run --locked --extra export examples/tone.py "$demo/model"
shohin eval "$demo/model" --dataset "$demo/model/clips.csv" --output "$demo/eval.json"
shohin run "$demo/model" "$demo/model/high.wav" --backend rtl --capture "$demo/run" --json > "$demo/result.json"
accord check "$demo/run" --rtl --json > "$demo/check.json"
python3 - "$demo" <<'PY'
import csv
import json
from pathlib import Path
import sys

folder = Path(sys.argv[1])
with (folder / "sweep.csv").open() as stream:
    rows = list(csv.DictReader(stream))
assert len(rows) == 20 and len({(r["width"], r["hidden"]) for r in rows}) == 20
assert int(rows[0]["cycles"]) == 15_864_200
scores = json.loads((folder / "eval.json").read_text())["summary"][0]
assert (scores["correct"], scores["known"], scores["false_triggers"], scores["unrelated"]) == (2, 2, 0, 1)
assert json.loads((folder / "result.json").read_text())["action"] == "high"
report = json.loads((folder / "check.json").read_text())
assert {"Lean schedule", "RTL replay", "decision"} <= set(report["checks"]), report
print("20 encoder shapes, 3 WAVs, high tone, Lean schedule and RTL replay passed")
PY
