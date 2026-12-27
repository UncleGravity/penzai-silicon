# Audio intent quickstart

Inference requires [model packages and audio](#models-and-collaborator-handoff). You can [estimate traffic](#estimate-the-encoder-cost) without either. The decisions here use 14 actions and a rejection policy. Scores from classifiers with different label sets are not directly comparable.

Run a WAV through the car classifier on a laptop. Both baselines return one of 14 named intents or **no action**. The teacher uses its original confidence threshold. The ternary model uses the original encoder architecture with 44 ternary-weight, 8-bit-activation feed-forward projections and a learned rejection gate. This comparison measures the behavior of both complete model packages, including their different rejection policies.

## Compare model packages

From the repository root, run the [public example](../../accord/README.md#check-a-recorded-decision) or evaluate local packages on the same labeled clips.

```sh
packages=artifacts/ml/runs/car-task-v2/packages
cli/shohin eval "$packages/teacher" "$packages/original-native" "$packages/fast-native" \
    --dataset verification/benchmarks/audio_intent/data/dev.csv
```

## Frozen CPU baseline

Use [uv](https://docs.astral.sh/uv/) in the repository root or the unpacked collaborator kit. The kit includes the two original exports and an independent evaluator.

```sh
uv sync --locked --no-install-project
.venv/bin/python -m verification.benchmarks.audio_intent compare --smoke
.venv/bin/python -m verification.benchmarks.audio_intent predict artifacts/ml/datasets/fish-intent/audio/train/train_crash_barrier_collision_01__train-daniel.wav
.venv/bin/python -m verification.benchmarks.audio_intent compare
```

The smoke check verifies all six expected decisions on three synthetic training clips. Both models recognize the crash and braking commands. On “My appointment is on Tuesday,” the teacher triggers `acceleration` and the ternary model returns no action. Reproducing that false trigger is part of the check.

For your own clip, run `.venv/bin/python -m verification.benchmarks.audio_intent predict my_clip.wav`. Add `--model teacher` or `--model ternary` to run one model. Audio is mixed to mono, resampled to 16 kHz and cropped to the first three seconds. The shortest supported clip is 20 ms. Each prediction runs the waveform frontend, encoder, adapter, BERT, classifier and decision on CPU.

## Compare on the same recordings

`.venv/bin/python -m verification.benchmarks.audio_intent compare` runs both models on all 68 Fish v1 validation recordings. It reports how many of the known commands were **correct**, **wrong**, or **rejected**. A **false trigger** is any action on unrelated speech, divided by the number of unrelated clips. The terminal lists disagreements and false triggers. Every clip's label, checksum, top intent, confidence, gate probability where applicable, and final action is in the timestamped JSON under `build/ml/audio-intent/`. The report also identifies the models, policies, manifest, runtime and inference code.

**Development baseline on CPU**

| Model | Correct known | Wrong known | Rejected known | False triggers on unrelated |
| --- | ---: | ---: | ---: | ---: |
| Teacher | 42/56 | 4 | 10 | 4/12 |
| Ternary | 43/56 | 4 | 9 | 0/12 |

The development set contains two synthetic voices. Twelve unrelated clips give a rough false-trigger estimate. Use this set to iterate and evaluate the selected candidate separately on the frozen test cohort. ASIC latency requires a separate hardware benchmark. [Clip provenance and split](data/README.md)

For a custom set, create a CSV with unique IDs, WAV paths relative to the CSV, and labels from the model's intent list. Use `unrelated` for a clip that should cause no action. The optional `sha256` column checks the original file bytes.

```csv
id,wav,label
car-01,clips/brakes.wav,braking_squeal
other-01,clips/appointment.wav,unrelated
```

```sh
.venv/bin/python -m verification.benchmarks.audio_intent compare --manifest clips.csv --output build/ml/my-run.json
```

## Models and collaborator handoff

This checkout uses `artifacts/ml/runs/car-task-v2/packages/{teacher,original-native}/`. Each baseline needs `package.json`, `frontend.onnx` and `full.onnx`. The launcher verifies their hashes before inference. To use the same exports in another location, pass `--model-root /path/to/packages` **before** `predict` or `compare`. A source-only Git clone needs the private inputs separately.

A private `build/ml/audio-intent/hackathon-kit.tar.gz` can bundle the experiment with the runner, lockfile, six model files and the 71 WAVs referenced by the two manifests. With an authorized copy, extract it into an empty directory and follow the [frozen CPU baseline](#frozen-cpu-baseline) instructions. Keep this archive private. The repository's software license does not grant rights to redistribute model or voice assets.

To rebuild the kit from a full checkout, run `uv run --no-project --python 3.11 -m verification.benchmarks.audio_intent.package_kit` from the repository root. All generated files stay under `build/ml/audio-intent/`.

## Estimate the encoder cost

The [estimator](lean.py) counts tiles, padding and bytes in both directions for two feed-forward pairs per layer. It needs only Python. This example uses 76 frames **after** subsampling and 11 encoder layers.

```sh
python3 verification/benchmarks/audio_intent/lean.py --frames 76 --width 176 --layers 11 --bits 2
```

Use `--bits 4` for dense INT4 or `--hidden` to override the default expansion of four times the width. The inputs are INT8 with K64 weight scales and FP32 readback.

**Treat the times as a single-row baseline.** The [cycle model](../../unit/test_audio_lean.py) assumes one row of 16 lanes at a time. Shohin can process two rows together, so these times do not predict its latency. Engine time covers compute. Serial time adds transfers at 25 MHz with no overlap or host stalls. Both exclude preprocessing, convolutions, attention, nonlinearities and the classifier.
