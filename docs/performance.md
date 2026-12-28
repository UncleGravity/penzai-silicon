# Running experiments on Shohin

**Should a layer with 15 outputs compute an extra zero?** On Shohin, sometimes.
Try it from the repository root. The examples generate their own inputs.

```sh
nix develop .#core
make runtime
python3 examples/padding.py
```

| Input rows | 15 columns | Pad to 16 | Effect on RTL cycles |
| ---: | ---: | ---: | ---: |
| 1 | 666 | 673 | 1.1% more |
| 16 | 5,856 | 4,545 | 22.4% fewer |

With 128 inputs per row and Q2 weights, the full 16-column panel can
[process two rows together](../hardware/ip/accelerator/core/fp32_matmul_engine.sv).
A single row gains nothing. Padding also increases traffic. The
[experiment](../examples/padding.py) checks every useful output against an
independent integer product and verifies that the extra column is zero.

## Pick a starting point

| Question | Run from the core shell | What you get |
| --- | --- | --- |
| Which dimensions should I train? | [`python3 examples/measure.py`](../examples/measure.py) | [20 feed-forward designs](architecture-search.md), one CSV row each |
| How do formats compare? | [`python3 examples/quantization.py`](../examples/quantization.py) | Five format costs and a separate Q2 numerical check |
| What changes between prefill and decode? | [`python3 examples/transformer.py`](../examples/transformer.py) | Seven projections of a decoder block with 8 or 2 KV heads |
| How much traffic can I afford? | [Tile search and transfer budgets](../verification/benchmarks/tiling/README.md#choose-a-tile-under-a-transfer-budget) | Switch to the Accord shell for scheduling checks |
| Would a wrong execution still give the right answer? | [Flip one wire bit](../verification/accord/README.md#check-a-capture-from-python) | See which check catches it with `uv run --locked --extra export python -m examples.check_capture` |

## Measure a new shape

Save a script as `build/sweep.py` and run `python3 build/sweep.py` from the
core shell. For a grid of widths, replace `CANDIDATES` in a copy of the
[architecture example](../examples/measure.py). To cap feed-forward
weights, keep pairs satisfying `2 * PAIRS * width * hidden <= budget`.

Use logical dimensions. For `X[M, K] @ W[N, K].T`, M counts input rows,
N counts outputs and K counts inputs per row. The runtime handles padding.

```python
from shohin import Matmul, measure

jobs = [Matmul(m=8, n=n, k=176, format="q2") for n in (63, 64, 65)]
rows = measure(jobs, backend="rtl")
for r in rows:
    print(r.n, r.padded_k, r.cycles, r.sent, r.received)
```

- `measure` returns one result per request in order. Use `reuse=True` to
  simulate each identical generated job once inside a single RTL batch.
  Count every call when computing totals. Duplicates share the same sample.
- `r.to_dict()` includes the worker hash, device profile, tiling, backend and
  measurement conditions. Save rows as JSON Lines under `build/` with the
  script, seed and Git revision. The [batch CLI](cli.md#batch-measurements)
  streams the same fields with your request ID.
- `trial.speedup_over(base)` divides baseline cycles by trial cycles. It
  rejects missing cycle counts, mixed workers, incompatible device identities
  and mixed profiling modes. It also checks generated versus supplied inputs.
  Verify that both experiments accomplish the same useful work before claiming a speedup.

## Find where cycles go

Run the same generated jobs with `measure(jobs, profile=True)` or add
`--profile` to an RTL batch. Read `eng_compute`, `eng_wait` and `sram_ops`.
The [engine](../hardware/ip/accelerator/core/fp32_matmul_engine.sv) counts
a compute cycle when it issues a MAC, scale or activation operation. Other
active cycles count as waits, including internal loads and stores. These
counts cannot tell you how long the host spent sending data.

Use the ordinary run for budgets. Reading counters after every tile adds
traffic. For `Matmul(76, 176, 704)`, 96 requests turn 477,196 bytes into
481,516. A 480,000-byte budget would give the wrong answer with counters on.

## Check real values

```python
import numpy as np
from shohin import project

x = np.array([[2, 5]], dtype=np.int8)
w = np.array([[1, -1], [0, 1]], dtype=np.int8)
run = project(x, w, backend="rtl")
np.testing.assert_array_equal(run.output, [[-3, 5]])
print(run.measurement.wire_bytes)
```

`project` accepts 2D INT8 activations and INT8 ternary codes (−1, 0, +1).
It returns INT32 sums. Apply model-specific scales on the host. For a
packaged classifier, use [`Model.run`](cli.md#python) with `profile=True`.
Record a separate, untimed run with `capture=...` for [Accord](../verification/accord/README.md).
Captures can contain private audio and model data.

## What to watch for

| Change | Why to measure it |
| --- | --- |
| Cross a multiple of 16 columns | A partial panel runs one row at a time. Fusing an activation also disables pairing. |
| Cross a scale group | K rounds up to 128 for Q1, 64 for Q2, 32 for Q4, Q8 and the batch Sherry fixture. Check `padded_k`. |
| Change scale values | The [tiler](../runtime/core/asic_tiler.cpp) skips identical scale uploads. Recheck with actual data for varying scales. |
| Move more results to the host | The [link](spec/physical-link.md) takes four bytes in and returns one byte per transfer. Compare each direction. |
| Reuse resident tensors or overlap transfers | Independent projections no longer model that schedule. Measure the actual sequence. Keep hardware on wait-first. |

**Time.** `cycles` counts simulated endpoint clocks, including protocol transfers and
waits. The return path is always ready. At 25 MHz, `cycles / 25_000` gives
device milliseconds. Adding wire time again double counts transfers.
`execute_ms` is elapsed worker time on the running computer. Reference and
chip runs report no RTL cycles. The chip backend resets real hardware and
requires [bring-up](../hardware/boards/shohin/host.md).

**Scope.** Batch jobs use generated inputs, unit scales and no per-tile
statistics requests by default. The standalone matmul diagnostic collects statistics
and uses different scales. Its costs can differ for the same shape.
Projection totals exclude host operations, KV traffic and real bridge delays.
Evaluate trained candidates separately for [accuracy and false triggers](cli.md#run-a-classifier).
