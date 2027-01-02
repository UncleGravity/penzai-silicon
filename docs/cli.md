# Running Shohin

Follow the [build instructions](workspace.md#build-the-runtime) once. Run the
examples from the repository root in the Accord shell. For CPU inference
alone, the [launcher](../cli/shohin) only needs uv and a model package.

## Run a classifier

```sh
test -f build/tone/package.json || uv run --locked --extra export examples/tone.py build/tone
shohin info
shohin inspect build/tone --input build/tone/high.wav --layers
shohin run build/tone build/tone/high.wav --backend rtl --profile
shohin eval build/tone --dataset build/tone/clips.csv
```

[Follow `high.wav` through the host and Shohin](inference.md) to see the values at each handoff.

`info` lists compiled backends without opening hardware. `inspect` shows where the work runs. With a concrete input, `--layers` reports the row count at each projection. Traffic estimates account for changes in row count between layers. [Evaluate](#evaluate-local-data) one or more packages on the same labeled WAVs.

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

Pass the path to an exported directory. For a training checkpoint, start
with the [tensor example](../research/README.md#with-a-pytorch-layer).
The [tone exporter](../examples/tone.py) builds every file below.

| File | Contents |
| --- | --- |
| `package.json` | Ordered, unique `intents`, `policy.kind` (`gate` or `no-gate`) and `artifacts` mapping filenames to SHA-256 digests |
| `frontend.onnx` | WAV models only. Input `audio` is mono FP32 `[1,samples]` at 16 kHz, 20 ms to 3 seconds. Outputs are `mel/features` in `[1,features,frames]` and `mel/features_lens` |
| `full.onnx` | CPU classifier. The runtime transposes the features to `[1,frames,features]` and feeds `mel`, `lengths` in that order |
| `host.onnx` | Split execution only. Append INT32 inputs `raw0`, `raw1`, … of shape `[1,rows,N]` and append INT8 outputs `a8_0`, `a8_1`, … of shape `[1,rows,K]` |
| `native-ffns.npz` | Split execution only. Ordered `layer_names` and one `<name>.codes_int8` per layer with ternary weights shaped `[N,K]` |

Both graphs return `probs` (one row in label order), `gate_probability`
and `action`. The graph chooses the action. Return the top label index or
the number of labels to reject. The CSV label `unrelated` is reserved for
inputs that should be rejected.

The manifest defaults to `"inputs": ["wav"]`. With `"inputs": []`, omit the
frontend, WAV and both feature inputs. Use `shohin run MODEL` for that case.

For split execution, set `model_metadata.native_ffns` to the projection count.
The host graph computes each tap using only preceding results and applies
its own scales and biases. Every projection uses INT8 activations and ternary
weights. Other formats are available through [kernel experiments](#kernels).
Check the interface with `shohin inspect MODEL --layers --input CLIP.wav`.
[Accord](../verification/accord/README.md#export-requirements) also inspects
the graph inside an export.

### Evaluate local data

```csv
id,wav,label
a,clips/low.wav,low
b,clips/high.wav,high
c,clips/silence.wav,unrelated
```

```sh
shohin eval ~/models/a ~/models/b --dataset ~/data/clips.csv --output build/comparison.json
```

Give each clip a unique ID. Relative WAV paths start at the CSV's directory.
A `sha256` column can pin the WAV bytes. The packages must use identical
labels in the same order. Reports include dataset, clip and package hashes,
runtime version and per-clip decisions. Choose a new output file for each run.

## Kernels

```sh
shohin bench matmul --m 8 --n 704 --k 176 --format q2 --backend rtl --profile
shohin bench ffn --frames 4 --backend rtl --profile
shohin diagnose --backend rtl --paired --march
```

Choose `q1` for binary weights, `q2` for ternary, `sherry` for sparse ternary, `q4` for INT4 or `q8` for INT8. `--overlap` compares an alternative upload schedule in simulation. The FFN kernel measures two projections that [reuse host buffers](inference.md#when-a-buffer-can-be-reused). See [first silicon](../verification/silicon/README.md) for memory tests.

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
or [compare 20 architectures](../research/speech/README.md).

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

Follow the [bench procedure](../hardware/boards/shohin/host.md#bench-checks).
Start with the [12.5 MHz image](../hardware/targets/kr260-host/README.md#programming-images)
and keep the bridge disarmed during image changes. Verify the loaded
firmware before accessing the chip. The bridge ID is shared with the
incompatible single-supply fixture. `shohin info` lists compiled backends
without checking the FPGA.

[Prepare a checkout](../verification/silicon/README.md#on-the-bench) on the KR260. To run commands remotely, set `SHOHIN_REMOTE_DIR` on your laptop to the checkout path on the board (default `/opt/shohin`). Build without Verilator on the board. Native benchmarks and diagnostics need only the workers, launcher and standard-library Python. Model runs also need uv, a writable environment and the model files.

```sh
shohin info --board ubuntu@kria
```

Replace `ubuntu@kria` with the SSH destination of your KR260. `--board HOST` runs the command there. All input, report and capture paths refer to the remote machine. `SHOHIN_SSH_IDENTITY` selects an optional SSH key. `BOARD` supplies a default host only for an explicit `--backend chip`. The CLI never changes the FPGA image. The chip driver accesses the bridge at `0xA0010000` and needs permission to open `/dev/mem`. The diagnostic resets the chip and overwrites SRAM.

## Optional ggml plugin

To build the shared backend for a matching stock ggml installation, set `GGML_SRC_DIR` to the directory containing `include/` and `src/` and `GGML_LIB_DIR` to its compiled shared library directory.

```sh
cmake -S runtime -B build/ggml -DSHOHIN_WITH_GGML=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build/ggml --parallel 4
ctest --test-dir build/ggml -R ggml --output-on-failure
```

The plugin accepts `SHOHIN_BACKEND=ref`, `rtl` or `chip`. Its default is `rtl` with Verilator enabled and `ref` otherwise.
