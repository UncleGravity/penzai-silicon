# Running Shohin

Use `nix develop .#accord` and `make runtime` from the repository root. This puts `shohin` and `accord` on PATH and builds the C++ workers in `build/runtime/`. For just the runtime, `nix develop .#core` works too. With your own toolchain use `cli/shohin` and `cli/accord`.

## Run a classifier

```sh
test -f build/tone/package.json || uv run --locked --extra export examples/tone.py build/tone
shohin info
shohin inspect build/tone --input build/tone/high.wav --layers
shohin run build/tone build/tone/high.wav --backend rtl --profile
shohin eval build/tone --dataset build/tone/clips.csv
```

[Follow `high.wav` through the host and Shohin](inference.md) to see the values at each handoff.

`info` lists compiled backends without opening hardware. `inspect` shows where the work runs. With a concrete input, `--layers` reports the row count at each projection. Traffic estimates account for changes in row count between layers. `eval` compares one or more packages with identical labels on a CSV of `id,wav,label`. WAV paths are relative to the CSV. An optional `sha256` pins each clip. Label out-of-domain examples `unrelated` to measure false triggers.

| `--backend` | What runs |
| --- | --- |
| `onnx` | The full classifier on the CPU. Default for model runs and evaluation. |
| `ref` | Host graph plus the C++ reference for Shohin operations. Default for kernels and diagnostics. |
| `rtl` | Same host graph and driver with the Verilated Shohin endpoint. |
| `chip` | Same operations through the KR260 bridge. Requires a prepared board. |

Use `--json` for scripts. `--warmup N --repeat N` times repeated runs. Choose a fresh directory for each `--capture DIR` run, then [check or compare recordings](../verification/accord/README.md#check-a-recorded-decision). Recordings can include audio, model parameters and local paths. Keep them private.

### Python

Run `uv run --locked python` in the checkout. The CLI uses this [same API](../runtime/python/shohin/model.py).

```python
from shohin import Model

model = Model.load("build/tone", backend="rtl")
result = model.run("build/tone/high.wav")
print(result.action, result.cycles, result.wire_bytes)
```

### Model packages

A directory contains `package.json` with labels, decision policy and artifact hashes, plus `full.onnx` with outputs `probs`, `gate_probability` and `action`. Split execution also needs `host.onnx`, `native-ffns.npz` and a matching `model_metadata.native_ffns` count. The host graph exposes INT8 activations as `a8_0`, `a8_1`, … and accepts the returned INT32 sums as `raw0`, `raw1`, … . See [the example exporter](../examples/tone.py).

- `"inputs": ["wav"]` uses `frontend.onnx` to produce `mel` and `lengths`. This is the default for existing speech packages.
- `"inputs": []` means the model provides all inputs internally. Omit the WAV in `shohin run MODEL` or call `model.run()`. The full graph must declare zero external inputs. The split graph can still receive accelerator results.

Both forms use the classifier output contract. A text prompt, a camera stream or a new kind of result would need its own adapter.

## Kernels

```sh
shohin bench matmul --m 8 --n 704 --k 176 --format q2 --backend rtl --profile
shohin bench ffn --frames 4 --backend rtl --profile
shohin diagnose --backend rtl --paired --march
```

The matmul kernel accepts `q1`, `q2`, `sherry`, `q4` and `q8`. `--overlap` compares an alternative upload schedule in simulation. The FFN kernel measures two projections that [reuse host buffers](inference.md#when-a-buffer-can-be-reused). See [first silicon](../verification/silicon/README.md) for memory tests.

## Batch measurements

```sh
shohin bench matmul --backend rtl --batch - <<'JSONL'
{"id":"expand","m":28,"n":704,"k":176,"format":"q2"}
{"id":"contract","m":28,"n":176,"k":704,"format":"q2"}
JSONL
```

Pass a file or use `-` for stdin. Each JSON line needs a string or integer
`id` and positive integer dimensions. The default format is `q2`. One worker
returns a `shohin.matmul.v1` record per job in order. It stops at the first
error, so check the exit status before ranking. [Measure from Python](performance.md#measure-a-new-shape)
or [compare 20 architectures](architecture-search.md).

## Interpreting results

For design comparisons, use **unprofiled RTL batches**. The same shape can
send different amounts of data depending on the scales and counter reads.

| Matmul command | Activation scales | Per-tile counter reads |
| --- | --- | --- |
| `--batch` | All 1 | Off |
| `--batch --profile` (RTL) | All 1 | On |
| Single shape with or without `--profile` | One per 32 inputs | On |

For a single shape, `--profile` displays counters already collected. For a
batch, it [adds transfers](performance.md#find-where-cycles-go). Compare the
`scales` and `stats` fields in JSON.

- **Device time** at 25 MHz is `cycles / 25_000` in milliseconds. Single-kernel
  runs call this count `rtl_cycles`. Transfers and waits are already included.
  The simulated return link is always ready.
- **Wire bytes** equal `sent + received`. Keep the two directions separate
  when evaluating a link change.
- **Wall time** measures elapsed time on the machine running the worker.
  Simulated projections exclude host layers and physical bridge delays.
  Test model quality separately with [labeled clips](#run-a-classifier).

## KR260

Start with the [P4 bring-up procedure](../hardware/boards/shohin/host.md) and the [bridge profiles](../hardware/targets/kr260-host/README.md). Keep the board disarmed during image changes. Check the loaded image and use the 12.5 MHz bring-up profile first. A successful `info` command only establishes which backends were compiled. The bridge ID is the same across profiles, including an older incompatible board. Verify the firmware separately before opening the device.

Use a checkout on the KR260 or set `SHOHIN_REMOTE_DIR` on your laptop to the path of a prepared checkout there (default `/opt/shohin`). [Build without Verilator](../verification/silicon/README.md#on-the-bench) on the board. Native benchmarks and diagnostics need only the workers, launcher and standard-library Python. Model runs also need uv, a writable environment and the model files.

```sh
shohin info --board ubuntu@kria
```

`--board HOST` runs the command over SSH. All input, report and capture paths refer to the remote machine. `SHOHIN_SSH_IDENTITY` selects an optional SSH key. `BOARD` supplies a default host only for an explicit `--backend chip`. The CLI never changes the FPGA image. The chip driver accesses the bridge at `0xA0010000` and needs permission to open `/dev/mem`. The diagnostic resets the chip and overwrites SRAM.

## Optional ggml plugin

To build the shared backend for a matching stock ggml installation, set `GGML_SRC_DIR` to the directory containing `include/` and `src/` and `GGML_LIB_DIR` to its compiled shared library directory.

```sh
cmake -S runtime -B build/ggml -DSHOHIN_WITH_GGML=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build/ggml --parallel 4
ctest --test-dir build/ggml -R ggml --output-on-failure
```

The plugin accepts `SHOHIN_BACKEND=ref`, `rtl` or `chip`. Its default is `rtl` with Verilator enabled and `ref` otherwise.
