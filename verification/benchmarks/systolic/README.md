# Shohin arithmetic and weight reuse

This experiment compares integer dot products and ways to share each weight
across input rows. It uses the [existing packing](../../../docs/spec/fp32-block-matmul.md)
and targets 25 MHz. Nothing here enters the release build.

The [16-lane V2 engine](paired/README.md) shares weights between two rows
over time. The [32-lane comparison](dual/README.md) runs both rows in
parallel and compares energy, power delivery and Penzai replay.

The [three-stage pipeline](pipeline/README.md) overlaps computation
with scaling and compares one SRAM access per cycle with simultaneous
weight and activation reads. The [power study](schedule/README.md)
compares host write schedules and scaler clock timing on the preferred
32-lane layout. The [power delivery study](delivery/README.md) tests
clock gating, on-die capacitors, bond wires and a new carrier supply.
The [routed accumulator comparison](delivery/banked/README.md) covers
two filler layouts, 25 MHz timing, conservative operation and shared-link arrays.

See the [routed controller comparison](controllers/README.md) for the five
implementations, including the cost of keeping FP32 sums on chip. The tables
below cover the initial scheduling model and isolated arithmetic.

With 16 columns, alternate between two rows of activations. Read a weight vector once and
use it for both rows before fetching the next. Each row needs its own set
of running sums. The second set adds 16 × 21 bits (42 bytes) of local state.
When there is only one input row, skip the second update.

## Where the reads go

The table counts 32-bit SRAM reads for the integer operands across the
projections of a 4 s speech clip (LibriSpeech 2902-9006-0006, cached relative
positions). Both mixed-precision models have the same shapes. The two clock
counts are for convolution INT4 and feed-forward INT4 respectively.

| Physical rows × columns | Local reuse | Extra bytes | Weight reads, M | Input reads, M | Booth clock floor, M |
|---|---|---:|---:|---:|---:|
| 1×16 | None | 0 | 172.10 | 38.06 | 210.16 / 210.16 |
| 1×16 | Alternate two rows | 42 | 86.90 | 38.06 | 174.87 / 172.63 |
| 2×8 | None | 0 | 153.75 | 76.12 | 229.87 / 229.87 |
| 2×8 | Replay operands | 128 | 86.90 | 38.06 | 177.58 / 175.50 |
| 2×16 | None | 0 | 86.90 | 38.06 | 124.96 / 124.96 |
| 2×16 | Alternate two row pairs | 84 | 44.30 | 38.06 | 88.79 / 87.75 |
| 4×8 | Replay operands | 192 | 44.30 | 38.06 | 90.70 / 89.95 |

One Q2 word holds 16 weights. Eight columns use half of it. Replaying the
other half takes 64 bytes per group of 32 terms (K32), plus 32 bytes of
activations per row. Q4 has a separate word for each half. The extra bytes
above count just replay data or additional sums. The [controller measurements](controllers/README.md) also include
scheduling, weight holding, multiplexers and clock gates.

[The count model](bounds.py) assumes one SRAM grant per clock, aligned panels,
lockstep physical rows, one clear per K32 and no reuse between 16-column
panels. Its floor is the larger of operand reads and arithmetic issue clocks,
assuming perfect overlap. Actual jobs also need SRAM service for scales,
FP32 partials and host accesses, plus control, pipeline and link time.
These are lower bounds for the specified schedules. External link bytes
are unchanged. A single-position Bonsai projection gets no row reuse.

Across nine paired clips, alternating rows saves 40.1–40.9% of operand reads.
Plain 2×8 adds 8.7–10.1%. The routed mesh keeps both halves of each
16-column panel in local sums, so it avoids this read penalty. It still needs
extra clocks to move data through the array.

## Mapped eight-lane arithmetic

[The RTL](shohin_pe.sv) starts with decoded weights, a shared signed activation
and an external step counter. Booth reconstructs the release arithmetic.
All mixed paths accumulate 32 products exactly in 21 signed bits. A zero
activation takes one step. Otherwise ternary uses one step on every path.

| Method | INT4 / INT8 steps | Area, µm² | Conv INT4, pJ/MAC | FFN INT4, pJ/MAC | Bonsai, pJ/MAC |
|---|---:|---:|---:|---:|---:|
| Booth | 2 / 4 | 45,992 | 27.52 | 26.91 | 27.76 |
| Serial bits | 4 / 8 | 38,728 | 29.24 | 28.36 | 25.48 |
| Canonical INT4 + serial INT8 | 2 / 8 | 49,221 | 28.92 | 28.27 | 28.83 |
| Canonical INT4 + Booth INT8 | 2 / 4 | 46,944 | 27.75 | 27.12 | 27.93 |
| Signed magnitude INT4 + serial INT8 | 3 or 4 / 8 | 41,009 | 26.45 | 25.74 | 25.97 |
| Ternary only, 14-bit sum | Unsupported | 23,254 | — | — | 16.96 |

A single −8 in an INT4 vector forces a fourth magnitude step. Neither captured
model needed that step. Signed magnitude lowered estimated active row power
from 4.79 / 4.75 to 4.18 / 4.16 mW, but took 9–10% more arithmetic clocks.
The resulting 4% energy advantage is small enough that wiring could reverse it.
On 16 lanes with two ABC recipes, estimated savings were 2–3%. Booth already
uses at most two signed powers for INT4. Canonical recoding changes only +2
and −6 and showed no consistent benefit.

The testbench checks all 70,400 single-product combinations per mixed method
in one-lane RTL, plus K32 limits, stalls, clearing and randomized vectors in
RTL and mapped gates. All six methods at 1, 8 and 16 lanes passed SS, TT and
FF timing. Worst setup and hold were +22.91 and +0.328 ns across both recipes.
[Constraints](sta.tcl) assume an ideal 40 ns clock, 23 ns high, 4 ns input
and output setup budgets and 20 fF output loads. This excludes placement,
wires, clock tree, SRAM, control, scaling, pads and supply effects.

Power uses TT 3.3 V, 25 °C, zero-delay mapped gate activity and OpenSTA.
The library omits internal energy for the accumulator flip-flops.
[The calibration](register_energy.py) integrates their cell supply in ngspice
for 00, 01, 11 and 10 transitions. The runner adds the unloaded values at
2 ps resolution using the simulated transition counts. A 20 fF sensitivity
check changes the internal estimates by under 1.5% after subtracting output
charging. The estimate omits physical glitches and clock distribution.

## Reproduce

Run from the repository root. Icarus Verilog 13 handles the RTL checks.
Mapping also needs Yosys 0.71, OpenSTA 3.1 and the project PDK at
`artifacts/pdk-18519922/gf180mcuD` or `--pdk PATH`. The optional data and
count tests use NumPy and Python 3.11+. Calibration uses ngspice 47.

```sh
bench=verification/benchmarks/systolic
out=$(mktemp -d)
python3 "$bench/run.py" --rtl-only --out "$out/rtl"
python3 "$bench/test_bounds.py"
python3 "$bench/run.py" --out "$out/mapped"
python3 "$bench/register_energy.py"
```

Optional replay uses local data. Supply either or both inputs to
`stimuli.py`. Audio expects `conv_int4.npz`, `ffn_int4.npz` and their
`-ls_dev_clean-203.npz` trace companions from the speech experiment's
`qad/verify_penzai.py --wide --trace`. Use `--clip` for other suffixes.
The nine clips used clean indices 203/315/420, other 176/214/301 and
VoxPopuli 200/249/27. Bonsai uses a hash-matched Bonsai-2 2B Q2_0 GGUF and
`artifacts/ml/runs/bonsai-block-20261118/reference` for block 3.

```sh
python3 "$bench/stimuli.py" --audio "$AUDIO" --gguf "$GGUF" --lanes 8 --out "$out/input"
python3 "$bench/run.py" --stimuli "$out/input" --trace-lanes 8 --out "$out/replay"
```

Each input CSV counts the full captured projections. The text files sample
253 K32 groups per workload (seed 37), including 220 ternary and 33 INT4
groups per speech model. Operand order is preserved inside each group.
Group boundaries are synthetic. Bonsai values average 1, 8 and 16 positions.
The runner emits `timing.csv` and, with replay, `energy.csv`. Use 16 for
both lane arguments to repeat at full width. Add `--alternate` to the
runner for the project's ABC recipe with the same sizing passes.
Use fresh output directories. The runner discards VCDs after analysis
and stops starting new trials below 20 GiB free.
