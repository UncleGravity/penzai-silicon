# Replay Bonsai projections

These optional checks use local weights and captured tensors. To compare decoder
shapes without either, run the [generated example](../../../examples/transformer.py)
as described in the [experiment guide](../../../docs/performance.md).

## Replay block 3 on the CPU and RTL

The [Bonsai-2 2B replay](replay.py) measures seven projections at 1, 8 and 16
token positions. Set the directories below to your copies of the model and captures.
The examples show the defaults. Run from the repository root.

```sh
export SHOHIN_MODELS="$PWD/artifacts/models"
export SHOHIN_BONSAI_REFERENCE="$PWD/artifacts/ml/runs/bonsai-block-20261118/reference"
nix develop .#accord --command python3 -m verification.benchmarks.bonsai.replay
```

The Q2 weights must be at `Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf` under
`SHOHIN_MODELS`. The three checks use different files under `SHOHIN_BONSAI_REFERENCE`.

| Check | Capture paths |
| --- | --- |
| Block replay | `m{1,8,16}/<projection>/input.f32le` |
| [One row](rtl.py) | `m1/attn_k/activations.q8` and `m1/attn_k/expected.f32le` |
| [FP32 accumulation](../validate_fp32_models.py) | `activations.q8`, `expected.f32le` and `native.f32le` under each `m1/<projection>/` |

The projections are `attn_q`, `attn_k`, `attn_v`, `attn_output`, `ffn_gate`,
`ffn_up` and `ffn_down`. Each starts from its own recorded input. Accord checks
the INT8 activations and FP16 scales against [NumPy](../../accord/core/quantization.py),
the output words against a CPU reference with tile depth 128 and the commands in Lean.

Read `build/verification/accord/bonsai/results.csv` for cycles and bytes per
projection. The totals exclude attention scores, softmax and other host work.

## Compare sequential and overlapping uploads

Run `nix develop .#core --command make benchmark-bonsai`. This drives
Verilator directly and checks the first 64 outputs of a single key projection
against the Python model. Overlap is a simulation experiment.

## Check accumulation with Python

The [numerical check](../validate_fp32_models.py) uses only the standard
library. Select one or more cases. For the Q2 example, pass the `m1` directory.

```sh
python3 -m verification.benchmarks.validate_fp32_models \
  --q2 "$SHOHIN_MODELS/Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf" "$SHOHIN_BONSAI_REFERENCE/m1"
```

Use `--q1 PATH` for a Bonsai 1.7B binary GGUF or `--audio PATH` for the
44-projection FastConformer `native-ffns.npz` export. These two checks generate
their own activations. A missing file or incomplete export fails the command.
