# Replay recorded Bonsai projections

Use [Accord](../../accord/README.md#try-it) with a paired Penzai checkout. This benchmark needs two private inputs.

- `$PENZAI_MODELS/Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf`. The model root defaults to the paired checkout’s `models/` directory.
- Recorded block inputs under `artifacts/ml/runs/bonsai-block-20261118/reference/` in the silicon repository.

From the silicon repository root, run

```sh
nix develop .#accord --command python3 -m verification.benchmarks.bonsai.replay
```

[The replay](replay.py) uses all seven projections in block 3 at 1, 8 and 16 positions. Each projection packs its weights once using device INFO, quantizes the recorded FP32 input rows, and runs on both transports. Each output word must match the fixed K128 CPU schedule. Lean checks the recorded commands and destinations. The three sizes share a client. Before the CPU and RTL runs, Accord compares every FP16 scale and INT8 activation against an independent [NumPy reference](../../accord/core/quantization.py).

`build/verification/accord/bonsai/results.csv` lists cycles and bytes in each direction per projection and position count. The printed totals cover the seven projections at each length, excluding attention and other host operations. Recorded inputs let us test each projection independently without propagating one layer’s numerical differences to the next.

## Check a single row against the Python model

Run `nix develop .#core --command make benchmark-bonsai` for the [standalone RTL check](rtl.py). It uses the same private inputs and compares sequential and overlapping uploads on 64 outputs of the key projection. This check drives Verilator directly and needs no Penzai build. Set `PENZAI` to the checkout that holds the GGUF under `models/`.
