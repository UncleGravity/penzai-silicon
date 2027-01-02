# Conformer and FastConformer on synthetic speech

We compared five classifier exports on the same 432 recordings. Each classifier
can choose one of 14 car-related actions or reject the clip. The ternary
FastConformer used about half the simulated projection time of the ternary
Conformer, missed 46 more commands and triggered 10 more times on unrelated speech.

| Export | Correct commands | False triggers | Median projection time | Median wire traffic |
| --- | ---: | ---: | ---: | ---: |
| Teacher | 226/336 | 69/96 | — | — |
| Conformer FP32 | 286/336 | 7/96 | — | — |
| Conformer ternary | 298/336 | 15/96 | 1.401 s | 15.16 MB |
| FastConformer FP32 | 283/336 | 7/96 | — | — |
| FastConformer ternary | 252/336 | 25/96 | 0.718 s | 8.28 MB |

[Aggregate results and checksums](results.json) · [Run a public shape comparison](../README.md)

## What we measured

![This study used 11 encoder blocks, an adapter, BERT and a classifier with a rejection gate. Each encoder block offloads four matrix products.](../../../docs/diagrams/speech-encoder.svg)

**Decisions** came from full ONNX graphs on one CPU thread. A rejected
command counts as a miss. Any action on unrelated speech counts as a false
trigger. The test includes all 48 clips flagged for review. Voices and
phrases repeat, and synthetic speech tells us little about microphone noise.

All five models use a confidence threshold of 0.3. The teacher uses that
threshold alone. The others also use a gate threshold of 0.6 for FP32
or 0.2 for ternary. These scores compare complete classifiers.
To isolate quantization loss, hold the decision rule fixed.

**Time and traffic** cover only the 44 feed-forward matrix products per clip.
Each ternary model uses 5,451,776 weights for those products. The host
handles scales, biases, nonlinearities, attention, convolutions and the
rest of the model.

For each distinct encoder length, the [evaluator](evaluate.py) simulates one
expansion and one contraction with real activations. It multiplies the cycles
and bytes by 22 because each pair uses the same dimensions, unit scales and
serial transfer schedule. The table gives medians across all 432 clips at
25 MHz. It excludes packing, host computation and FPGA stalls. The other three
exports ran entirely on the CPU.

**Runtime sensitivity** matters for these checkpoints. Switching CPU execution
from one thread to four changed 3 Conformer and 7 FastConformer decisions in
the ternary models. Comparing one thread with archived PyTorch decisions
gave 7 and 9 differences respectively. Small differences before rounding can
change the integer inputs even when Shohin computes every sum correctly.

## Reproduce the study

The original exports and recordings are private. For other models use
[`shohin eval`](../../../docs/cli.md#run-a-classifier). To repeat this
study, point `packages` at the directory containing the five exports listed
in [results.json](results.json). Run from the repository root.

```sh
nix develop .#accord
packages=/path/to/packages
uv run --locked python -m research.speech.conformer.evaluate \
  --packages "$packages" --test --check-threads 4 --kr260 --rtl
```

Every export needs `package.json`, `frontend.onnx` and `full.onnx`.
The [reference evaluator](exports.py) verifies the package hashes.
Repeat `--model` to select a subset. For the ternary Conformer and
FastConformer, use `--model original-native --model fast-native`.

| Option | Additional inputs |
| --- | --- |
| `--test` | Each package's `test-cohort.npz` contains the same held-out recordings, labels and archived decisions |
| `--kr260` | Compare against saved KR260 CPU decisions in `kr260-cohort-audit.json` and `kr260-cohort-audit.predictions.npz` per package. No board connection required |
| `--rtl` | `host.onnx` and `native-ffns.npz` for each ternary package |
| `--audio-root DIR` instead of `--test --kr260` | [68 development WAVs](data/dev.csv) under `DIR/validation`. Add `--smoke` to check [six expected decisions](data/smoke.csv) on three WAVs under `DIR/train` |

The development split has 56 commands and 12 unrelated clips from two
synthetic voices. Its 17 phrase families and voices are separate from training
and test. Use it when choosing candidates. Keep per-clip reports in
`build/verification/accord/evaluate/` private.

## Replay one recording

The [replay](replay.py) checks every projection and feeds the RTL results
back into the host graph. Add `--graph` to check 22 residual blocks and
[two buffer layouts](../../../verification/accord/README.md#check-a-feed-forward-block)
per block. The [graph adapter](ffn.py) targets these exact opset 18 exports.

```sh
uv run --locked --extra export python -m research.speech.conformer.replay \
  "$packages/original-native" --clip 0 --check-rounding --graph
```

`--clip` uses `fixtures.npz`. Use `--test-index 73` instead for a held-out
recording. Reports go to `build/verification/accord/speech/`. Replay fails
when the final decision disagrees with the saved fixture, even when full
and split ONNX agree. For example, FastConformer fixture 0 has a rounding
difference at layer 7 and a changed decision. The archived codes alone
cannot establish the original floating-point value.
