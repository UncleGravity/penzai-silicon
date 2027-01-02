# Running experiments on Shohin

**When does adding a zero column save cycles?** Run the
[padding experiment](../examples/padding.py) from the repository root.
It generates its own inputs.

```sh
nix develop .#core
make runtime
shohin info
python3 examples/padding.py
```

Check that `shohin info` lists `rtl`. The core shell sets `PYTHONPATH` so
`python3` imports the local package. Outside Nix, with the [workers built](workspace.md#build-the-runtime),
use `cli/shohin info` and replace `python3` with `uv run --locked python`.

| Input rows | Cycles for 15 columns | Cycles for 16 | Change | Wire bytes |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 666 | 673 | 1.1% more | 1,001 → 1,009 |
| 16 | 5,856 | 4,545 | 22.4% fewer | 3,941 → 4,009 |

With 128 inputs per row and ternary (`q2`) weights, the full 16-column panel can
[process two rows together](../hardware/ip/accelerator/core/fp32_matmul_engine.sv).
A single row gains nothing. The script checks every useful output against
an independent integer product and verifies that the extra column is zero.

## Pick a starting point

| Question | Run from the core shell | What to compare |
| --- | --- | --- |
| Which dimensions should I train? | [`python3 research/speech/explore.py`](../research/speech/explore.py) | [20 feed-forward designs](../research/speech/README.md) in CSV |
| How do formats compare? | [`python3 examples/quantization.py`](../examples/quantization.py) | Five format costs and a separate Q2 numerical check |
| What changes between prefill and decode? | [`python3 examples/transformer.py`](../examples/transformer.py) | Seven projections of a decoder block with 8 or 2 KV heads |

For scheduling checks, use [`nix develop .#accord`](workspace.md#build-the-runtime) to
[choose a tile under a transfer budget](../verification/benchmarks/tiling/README.md#choose-a-tile-under-a-transfer-budget).

## Measure a new shape

For `X[M, K] @ W[N, K].T`, M counts rows, N counts outputs and K counts
inputs per row. Supply logical dimensions and let the runtime pad them.
Save this as `build/sweep.py` and run `python3 build/sweep.py`.

```python
from shohin import Matmul, measure

jobs = [Matmul(m=8, n=n, k=176, format="q2") for n in (63, 64, 65)]
rows = measure(jobs, backend="rtl")
for r in rows:
    print(r.n, r.padded_k, r.cycles, r.sent, r.received)
```

- `measure` returns one result per request in order. With `reuse=True`,
  identical jobs share one simulation within the RTL batch.
- Save `r.to_dict()` as JSON Lines under `build/` with the script, seed and
  Git revision. It includes the worker hash, device profile, tiling, backend
  and measurement conditions. The [batch CLI](cli.md#batch-measurements)
  adds your request ID.
- `trial.speedup_over(base)` divides baseline cycles by trial cycles and
  checks the worker, device, profiling mode and operand source. Check that
  both jobs do the same useful work.

## Find where cycles go

Run the same generated jobs with `measure(jobs, profile=True)` or add
`--profile` to an RTL batch. Read `eng_compute`, `eng_wait` and `sram_ops`.
The [engine](../hardware/ip/accelerator/core/fp32_matmul_engine.sv) counts
a compute cycle when it issues a MAC, scale or activation operation. Other
active cycles count as waits, including internal loads and stores. These
counts cannot tell you how long the host spent sending data.

Use an unprofiled batch for budgets. For `Matmul(m=76, n=176, k=704)`, reading
counters after each of 96 tiles raises traffic from 477,196 to 481,516
bytes. Only the unprofiled run fits a 480,000-byte budget.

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
Record a separate, untimed run with `capture=...` to
[check a capture with Accord](../verification/accord/README.md#check-a-capture-from-python).
Captures can contain private audio and model data.

## What to watch for

| Change | Why to measure it |
| --- | --- |
| Cross a multiple of 16 columns | A partial panel runs one row at a time. Fusing an activation also disables pairing. |
| Cross a scale group | The benchmark pads K to a multiple of 128 for `q1`, 64 for `q2` and 32 for `q4`, `q8` and `sherry`. Check `padded_k`. |
| Change scale values | The [tiler](../runtime/core/asic_tiler.cpp) skips identical scale uploads. Recheck with actual data for varying scales. |
| Move more results to the host | The [link](spec/physical-link.md) takes four bytes in and returns one byte per transfer. Compare each direction. |
| Reuse resident tensors or overlap transfers | Independent projections no longer model that schedule. Measure the actual sequence. On the carrier, [wait for each tile to finish](project-status.md#first-power-up) before uploading the next weights. |

Read [how to interpret timings](cli.md#interpreting-results) before
comparing batch and standalone runs. The `chip` backend resets real
hardware and requires [bring-up](../hardware/boards/shohin/host.md).
