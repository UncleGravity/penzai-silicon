# Accord · Checking inference on Shohin

Accord checks an inference by comparing its recorded inputs, intermediate
tensors and outputs with an independent execution of the model. For offloaded
projections it also checks the commands and data sent to Shohin.

| What do you have? | What can you check? |
| --- | --- |
| A classifier [recording](#check-a-recorded-decision) | Input and model identity, quantization, matrix products, transfer schedule and decision |
| Two recordings | The [first difference](#check-a-capture-from-python) in their shared evidence |
| An [execution plan](#check-a-feed-forward-block) | Whether each operation sees the correct value and whether a buffer can be reused |
| RTL and a [hardware contract](#what-is-proved) | Specific arithmetic and scheduling properties under stated assumptions |

## Check a recorded decision

Run these commands from the repository root. The example reuses the tone model from the [CLI guide](../../docs/cli.md#run-a-classifier) or creates it on the first run. Each run saves a fresh pair of recordings.

```sh
nix develop .#accord
make runtime
test -f build/tone/package.json || uv run --locked --extra export examples/tone.py build/tone
export RUNS=$(mktemp -d build/runs.XXXXXX)
shohin run build/tone build/tone/high.wav --backend ref --capture "$RUNS/ref"
shohin run build/tone build/tone/high.wav --backend rtl --capture "$RUNS/rtl"
accord check "$RUNS/ref"
accord diff "$RUNS/ref" "$RUNS/rtl"
accord check "$RUNS/rtl" --rtl
```

- `check RUN` reopens the model and any input WAV recorded in `manifest.json`. Use `--model DIR` and `--input WAV` if you moved them. Their hashes must match. Captures contain audio and weights. Keep them private and check only trusted packages.
- CPU checks cover preprocessing, full graph outputs and the decision. Split runs also check each actual matrix operand against the full ONNX graph, reconstruct row rounding and integer sums, and check the recorded [command frames](../../docs/spec/fp32-block-matmul.md) in `tensors.npz` against the ternary (Q2) schedule, which waits for each tile to finish before uploading new weights. Labels come from the expected tile order and matching bytes. Identical bytes cannot reveal a source swap. Internal host buffer lifetimes are outside this recording.
- The report lists each completed check. If Lean is on PATH, it also checks the decoded schedule. `--rtl` rebuilds the host observer and replays captured projections on simulated Shohin. Use the Nix shell for both checks.
- `diff A B` compares common checkpoints without rerunning either model. It stops at the first difference. `--all` shows one difference per changed tensor. For kernel benchmarks it compares command bytes and FP32 output bits, excluding return telemetry. Kernel captures lack a reference model, so only `diff` accepts them.

Both commands support `--json` and return a nonzero exit code for a mismatch or incomplete evidence.

### Export requirements

Start with the [model package contract](../../docs/cli.md#model-packages).
For a split recording, Accord also looks inside the ONNX graphs.

- In `full.onnx`, expose each projection as a single float `MatMul` whose
  left input comes from a cast of `a8_i`. The [checker](host/offline.py)
  also recognizes named projections from the Conformer study.
- In `host.onnx`, the last four operations producing each INT8 tap must be
  `Div → Round → Clip → Cast`. Accord independently checks the
  [row scales and codes](#where-rounding-happens).

An equivalent graph with different operators may run in the inference engine
and still need a separate observer. The tone example demonstrates the
supported structure. Graph proofs and host buffer lifetimes require a separate
plan, so those two checks appear as skipped on a recording.

## Check a capture from Python

After `make runtime`, run the [example](../../examples/check_capture.py) from the repository root. It generates the tone model, records a reference run and flips one wire bit in a temporary copy. The decision still says `high`. Accord locates the changed byte and rejects the frame because its CRC no longer matches.

```sh
uv run --locked --extra export python -m examples.check_capture
```

In the same shell as [the first example](#check-a-recorded-decision), run `uv run --locked --extra export python`.
For a script saved as `build/probe.py`, use `uv run --locked --extra export python -m build.probe`
from the repository root. This puts the source package ahead of generated files.

```python
import os
from pathlib import Path
from verification import accord

runs = Path(os.environ["RUNS"])
report = accord.check(runs / "ref")
print(report["checks"], report["skipped"])
comparison = accord.diff(runs / "ref", runs / "rtl")
print(comparison["compared"], comparison["differences"])
```

`check` returns the CLI’s JSON fields as a dictionary and raises an exception on failure. Pass `model=` or `input=` to relocate files and `rtl=True` to require replay. The report explains each skipped check. In particular, checking ONNX outputs and a Lean schedule leaves the graph proof and host buffer lifetimes to the [feed-forward test](#check-a-feed-forward-block).

`diff` compares the shared evidence and returns `status` of `passed` or `different`. Use `all=True` for the first difference in every changed tensor. A match against an ONNX-only recording cannot validate wire traffic.

In `tensors.npz`, projection `i` has INT8 activations `x{i}`, INT32 sums `y{i}` and
wire bytes `tx{i}` and `rx{i}`. Indices start at zero in manifest order.

## Try it

Run from the repository root with generated inputs. These checks work without a board.

| Command | Coverage |
| --- | --- |
| `nix develop .#accord --command make accord-quick` | Host quantization, CPU and RTL projections, Lean schedules and a residual feed-forward block with eight fault tests |
| `nix develop .#accord --command make accord` | Lean proofs, hardware assertions, Q2 and Sherry replays, two-layer handoffs and repeated use of packed weights |
| `nix develop .#accord --command make accord-stress` | Full suite plus 64 seeded projection shapes per schedule, 100 two-layer shapes and deliberate faults that must be caught |

Read `build/verification/accord/report.json` for the outcome of each phase, the source revision and whether the checkout had local changes. Git metadata is optional.

For performance experiments, [compare tile sizes and encodings](../benchmarks/tiling/README.md) with synthetic inputs. With private model files, [compare speech models](../../research/speech/conformer/README.md), [replay a decision](../../research/speech/conformer/README.md#replay-one-recording) or [measure Bonsai projections](../benchmarks/bonsai/README.md).

## Where to look

The [runner](__main__.py) brings together four parts.

| Directory | Responsibility |
| --- | --- |
| [core](core/) | Graph and projection proofs, tensor lifetimes, AIGER reader, traces and reports |
| [shohin](shohin/) | The chip’s command rules, memory map, scheduling checks and hardware proof harnesses |
| [host](host/) | C++ capture of the tiler's commands, payloads, destinations and results |
| [tests](tests/) | Projection cases and deliberate errors that exercise the checker |

## Check a feed-forward block

The [public test](tests/conformer.py) generates three rows of 176 inputs and expands each row to 704 values. To use trained weights and recordings, [run speech replay with `--graph`](../../research/speech/conformer/README.md#replay-one-recording).

```text
input (176) ───────────────────────────────────────────────────────────┐
   └─ LayerNorm → linear (704) → SiLU → linear (176) → multiply by ½ → add
```

Each linear layer quantizes rows, calls Shohin for the integer dot products, then applies row scales, column scales and bias on the host. The [contract](host/conformer.py) specifies the graph separately from the operations recorded during replay. The two plans use dedicated buffers or reuse storage after the last read. The latter also loads an independent bias while the projection is pending.

- [Python](core/graph.py) checks byte ranges, live values and completion. Replay writes the captured tensors to a host workspace and checks the bytes consumed at each read. These are proposed layouts. The size excludes runtime internals, kernel scratch and device memory.
- [Lean](core/Graph.lean) checks that each slot operation resolves to a reference expression and the final slot holds the requested result. `Graph.sound` proves this preserves the result for any pure operators satisfying the graph equations. It relies on the adapter for the operator labels and the connection to the separately checked projection traces. Floating-point primitives are tested on concrete inputs.
- The fault tests try an early read, partial destruction of the residual, an overwrite during a projection, an out-of-range write, a stale scale, a skipped bias, the wrong residual and the wrong quantization granularity. The public block’s first bias is zero, so skipping it would pass an output comparison.

Open `build/verification/accord/graph/reuse.graph` after the quick check. `NODE` records describe the logical values. `STEP` records use byte offsets. Comments name the operands and mark waits checked by Python. The corresponding device commands are in `conformer.trace`.

## Where rounding happens

Two programs can agree on every matrix product while sharing the same incorrect input. Accord [calculates the expected bytes](core/quantization.py) separately.

| Input | Scale | How a half step becomes INT8 |
| --- | --- | --- |
| Host FP32 activations | One FP16 scale per 32 values. Zero clears the block. | Ties away from zero, so −6.5 becomes −7 |
| Speech host graph | One FP16 scale per row, at least 2⁻²⁴ | Ties to even, so −6.5 becomes −6 |

Both divide the peak magnitude by 127 in FP32, store the scale with ties to even, then divide by the stored scale and clamp the codes to ±127. Shohin’s conversion between resident layers uses a separate [hardware rule](shohin/Requant.lean).

The [public test](tests/numerics.py) exercises both conventions, rejects changed input bytes and checks the resulting schedules. It uses synthetic speech inputs. The [optional speech probe](../../research/speech/conformer/README.md#replay-one-recording) checks the ONNX graph itself. These are numerical comparisons on the supplied inputs.

## Inspect a projection

The runtime splits a large matrix multiplication into jobs that fit Shohin’s 16 KiB scratchpad. Each job covers a rectangle of outputs and a slice of the inner dimension, K. The first slice sets `FIRST` to start from zero. Later slices reload the partial sums from SRAM. The host can read the rectangle once every group of 32 products has contributed in order.

From the repository root, enter `nix develop .#accord` and run `make accord`. Then compare two tile sizes for the same 9 × 67 × 320 projection. Each capture must succeed before checking its trace.

```sh
cd build/verification/accord
./host/capture seq rtl 9 67 320 256 > wide.trace &&
  ./host/capture seq rtl 9 67 320 128 > narrow.trace &&
  LEAN_PATH=. lean --run Schedule.lean wide.trace narrow.trace
```

The arguments are schedule (`seq` or `overlap`), transport (`cpu` or `rtl`), M, N, K and maximum K per job. With one scale per 64 weights (K64), both K and the tile limit must be multiples of 64. The maximum tile depth is 256. The fixture generates deterministic inputs and checks each output, including the sign of zero. Timing starts after reset and device INFO. To inspect an overlap experiment, run `lean --run Schedule.lean --allow-overlap file.trace` with the same `LEAN_PATH`. Otherwise the checker rejects any upload before WAIT.

### Why order matters

Swap the two middle slices of a 1 × 1 × 1024 projection. Both orders send legal commands. Whether an output comparison reveals the mistake depends on the scales.

| Four contributions in the intended order | Ordered result | Swapped result | Schedule check on swap |
| --- | ---: | ---: | --- |
| 1, 1, −1, 1 | 2 | 2 | Reject |
| 2²⁴, 1, −2²⁴, 1 | 1 | 2 | Reject |

Shohin’s adder loses the first 1 when adding it to 2²⁴. Moving the cancellation earlier preserves both ones. The CPU model and RTL agree on all four results. The two failing traces in `unit-swap.log` and `rounded-swap.log` point to the same RUN.

```text
line 12 (RUN 16900 16777473 0 0 0 0 0 0): expected K=256, got K=512
```

### Why output placement matters

A tiler can send the correct commands and still copy columns 0–63 into 64–127 and vice versa. If the panels are identical, both a wire comparison and a numerical comparison pass. The `swap_columns` control deliberately makes that mistake in a test copy. Lean reports the first wrong destination in `columns-equal.log`.

```text
line 9 (READ 12288 256 0 64): host destination (0,64), expected (0,0)
```

[Capture](host/trace.hpp) first runs a CPU-only copy of the tiler with labels on each weight tile, each 32-bit activation word and each output word. This catches a repeated row even on silence. Reading the finished matrix reveals the destination of every word, including row strides. A second run uses unaltered data. The command sequences must match, every operand and scale must match its independently constructed wire image at use, and every returned word must match the corresponding host value. Only the second run contributes to the reported cycles and bytes. This assumes indexing is independent of the data values. Scale values are unchanged in the labelled run. Lean checks that enough scale bytes are resident. Capture checks the actual required prefix before each job.

## What is proved

- [Schedule](shohin/Schedule.lean) tracks the active bank, operands, partial sums and host destinations. Each completed projection must satisfy `projectionOK` from [Projection](core/Projection.lean). Its theorem gives every requested output exactly one tile, its correct host coordinate and the same ordered sequence of updates as an unsplit computation. The [accumulation proof](core/Accumulation.lean) permits rounding at each step. It assumes each individual update is correct.
- [Yosys](shohin/bridge.py) exports the two [combinational reference policies](shohin/rtl/policy.sv) and checks the exported gates against a fresh elaboration. [Aiger](core/Aiger.lean) reads the named inputs, AND gates and outputs into Lean. [Equiv](shohin/Equiv.lean) checks agreement with [Policy](shohin/Policy.lean) for all inputs. The trust boundary includes Yosys, the reader and its bit wiring, and Lean’s native decision procedure.
- [Sherry](shohin/Sherry.lean) proves a bijection between the 32 codes and valid ternary quartets. [The unpacker](shohin/rtl/sherry.sv) checks the hardware against that decoder by induction for arbitrary input gaps, output stalls, resets and clears, starting in reset with Sherry selected. The two covers exercise immediate and buffered handoffs. Progress requires the environment to supply and consume data.
- [Requant](shohin/Requant.lean) checks the scale and reciprocal lookup tables against integer division for every block peak. [The byte check](shohin/rtl/requant.sv) uses Yosys SAT to check rounding, cutoff and saturation for every value and configuration. These are combinational checks. The chain exercises finding the maximum and carrying the configuration between passes in simulation.
- [SymbiYosys](shohin/rtl/transactions.sby) checks the [controller ports](shohin/rtl/transactions.sv) against those policies. Reset safety passes induction. Starting at reset, the bounds are 16 steps for READ/WRITE headers, 34 for RUN and 29 for a two-word WRITE at 0x1ff8. Host words are consecutive, stalls vary within the bounds and eight witnesses exercise acceptance and rejection.
- The [engine check](shohin/rtl/accumulation.sv) exercises a 2 × 16 × 64 unit-product tile. Each prior sum independently ranges from 64 to 95. FIRST must skip those reads and write 64. Continuation must reload all 32 words and add 64. The [500 half-step bound](shohin/rtl/accumulation.sby) includes completion by cycle 240 with immediate grants and three-cycle memory responses.

These checks leave arbitrary C++ executions, every possible FP32 input and physical hardware behavior outside the proof. The [optional ggml tests](../runtime/test_ggml_plugin.cpp) check packed weight reuse and invalidation separately.

## Reading a trace

`PROJECT M N K format group` begins a projection. Format 1 denotes Q2 and 2 denotes Sherry. Group is the number of weights per scale. Each WRITE lists a byte address and length. Operand writes also carry the starting row (X) or column (W), width, K offset and depth. Scale writes carry only their address and length. RUN lists eight descriptor words. WAIT marks the completion barrier in the schedule. `READ address bytes row column` records the observed host origin.

**A standalone trace checks scheduling only.** Lean trusts its labels. A failed numerical comparison can still produce a valid trace. Use the combined runner to check the bytes and results too.

**On hardware, wait for each tile to finish before uploading new weights.** Shohin permits an upload to the idle weight bank while computing. The separate [power study](../electrical/power/README.md) found supply excursions in three of five overlap controls under increased resistance or wider tolerance. Accord checks digital behavior.
