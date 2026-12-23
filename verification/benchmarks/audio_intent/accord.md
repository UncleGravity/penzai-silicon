# Compare speech models

Use the full silicon repository. From its root, run `./audio-intent compare --smoke` from the [audio quickstart](README.md) to create the Python environment. For `--rtl` and strict replay, use the [paired Penzai checkout](../../accord/README.md#try-it).

The [evaluator](evaluate.py) defaults to the five pinned private exports under `artifacts/ml/runs/car-task-v2/packages/`. Repeat `--model` to select a subset.

```sh
build/ml/audio-intent/.venv/bin/python -m verification.benchmarks.audio_intent.evaluate \
  --model original-native --model fast-native --check-threads 4
nix develop .#accord --command build/ml/audio-intent/.venv/bin/python \
  -m verification.benchmarks.audio_intent.evaluate --rtl
```

The default uses 68 synthetic development recordings. It checks clip identity, waveform bytes and labels across packages. Correct actions use known commands as the denominator. False triggers use unrelated speech. Each model retains its own decision policy. The FP32 and ternary exports have different rejection thresholds, so this compares deployed packages.

- **Host stability.** The baseline uses one CPU thread. `--check-threads 4` runs each waveform again with four. Small floating-point differences can cross an INT8 or FP16 rounding boundary. The report counts changed decisions against the local baseline.
- **Frozen evaluation.** Use `--test` after choosing a candidate. It includes all 432 archived recordings, marks review flags and compares against the saved PyTorch decisions. Add `--kr260` to compare against archived four-thread CPU predictions. This option checks the saved files locally.
- **Accelerator cost.** `--rtl` measures the first expansion and contraction at each distinct encoder length on Penzai and the Verilated endpoint. Lean checks the commands. Both native packages repeat this pair 22 times with unit scales on the wire. The estimate counts 44 projections, excluding host work, packing, FPGA and link stalls. The other packages run entirely on the host. The figures describe a 25 MHz simulation.

Read the per-clip JSON under `build/verification/accord/evaluate/` for actions, confidence, gate output, cycle estimates and wire bytes. Differences between runtimes are measurements here. Use the replay below for strict equality checks.

## Check a speech decision

[Speech replay](speech.py) uses the same audio environment and private exports, including the host graph, native weights and saved tensors.

```sh
nix develop .#accord --command build/ml/audio-intent/.venv/bin/python -m verification.benchmarks.audio_intent.speech
nix develop .#accord --command build/ml/audio-intent/.venv/bin/python -m verification.benchmarks.audio_intent.speech --model fast --clip 0
```

For each saved waveform, the host graph produces an INT8 activation at each of 44 projections. With ternary weights and unit scales the dot products are exact integers in Shohin’s FP32 range. Penzai’s CPU model and Verilated endpoint must both match every NumPy INT32 sum before that tensor is fed back. The host applies scales, biases and nonlinearities. These trained weights use Q2. The replay verifies all activations again after the last projection and compares logits, gate probability and decision to the full ONNX graph.

On the three training fixtures, replay also checks the archived INT8 activations against the archived INT32 sums. Changed inputs run separately, so saved answers cannot influence the live decision. The trace and cost must match between archived and live inputs and across all 22 repeated pairs. The CSV identifies the first layer where bytes differ. A changed final action against the archive exits nonzero even when both live paths agree.

The second example can exit nonzero. A scaled input of −5.5 at `encoder.layers.7.feed_forward2.linear2` rounds to −6 with ties to even. The FastConformer clip 0 archive contains −5. The action can change from angry honking to glass smashing. Keep the host runtime, package and thread count with each result.

Pass `--test-index 73` to select a held-out recording from `test-cohort.npz`. Repeat the option for more recordings. Results under `build/verification/accord/speech/` report projection cycles and wire traffic only. Re-evaluating the host graph at each boundary is a diagnostic and its runtime is excluded.
