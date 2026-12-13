# Sharing weights across input rows

[Read the 25 MHz comparison](RESULTS.md) for latency, routed area, energy and current.

[The experimental controller](tile_mac.sv) reads a 32-term block of packed
ternary or INT4 weights and signed INT8 inputs. It emits 16 exact integer
dots per live row. The production engine and its host protocol are unchanged.

| Mode | Cells | Live rows | Operation |
|---|---:|---:|---|
| baseline | 1×16 | 1 | Broadcast one activation to 16 columns. |
| alternate | 1×16 | 1–2 | Hold a weight vector and alternate between two sets of sums. |
| systolic | 2×8 | 1–2 | Pass activations east and Booth digits south through registers. |
| wide | 2×16 | 1–4 | Broadcast two activations and alternate between pairs of rows. |
| mesh | 4×8 | 1–4 | Four systolic rows with the same eight-column packing. |

Each eight-column array consumes two halves of a 16-column panel in turn.
A second sum per cell lets the mesh keep both halves local. This avoids
the operand replay buffer in the [initial scheduling model](../README.md).
The mesh still pays for skew registers and the last wave through the array.

## Boundary and checks

The parent must launch only while idle, set the live row count in range
and supply each accepted read exactly three rising edges later. The relative
word address is 0–63 for weights and 64 + 8 × row + word for inputs. One
grant is allowed per clock. The four-word weight queue counts outstanding
requests. Once a product starts, its last slice consumes the old word by
the fourth edge, so the controller can request its replacement on the first.
Each local clock enable is sampled on the falling edge. A zero input can
skip the high INT4 slice when all active physical rows in that step agree.

The testbench checks signed dots against independent integer multiplication,
including −128 × −8, waits on both interfaces, reset during a job, row tails
and the final transfer. The [scaler test](scale.py) uses the actual
[seven-stage scaler](../../../../hardware/ip/accelerator/core/fp32_block_scaler.sv)
with the [local FP32 registers](prior_bank.sv). It checks 512 updates against
the [reference arithmetic](../../../../model/fp32_matmul.py) over eight K32
steps with deterministic operands and scales. This arithmetic test changes
format between blocks. A host descriptor uses a single format.

The command decoder, global arbiter, scale fetch, epilogue and return link
are outside these blocks. Binary, Sherry and INT8 weights still need their
release paths if this prototype is integrated.

## Run locally

From the repository root, the basic test uses Icarus Verilog 13 and Python 3.11+.

```sh
c=verification/benchmarks/systolic/controllers
out=$(mktemp -d)
python3 "$c/flow.py" --out "$out/check"
```

For the optional captured workloads use the [parent input guide](../README.md).
The speech files and Bonsai GGUF stay outside Git. Either dataset works alone.
The CSV comparison uses the release traces listed in [release_cycles.csv](release_cycles.csv).
It assumes the same captures, cached positions and tiling.

```sh
python3 "$c/row_samples.py" --audio "$AUDIO" --gguf "$GGUF" --all-clips --out "$out/panels"
python3 "$c/flow.py" --out "$out/rtl" --inputs "$out/panels"
python3 "$c/row_score.py" --vectors "$out/panels" --logs "$out/rtl/logs" \
    --out "$out/latency.csv" baseline alternate systolic wide mesh
```

With speech captures, check each sampled job against a second implementation
of the no-stall schedule. It counts all activations, including INT4 zero
skips, and uses the same release anchor. This produces the speech times in
the results table.

```sh
python3 "$c/check_schedule.py" --vectors "$out/panels" --logs "$out/rtl/logs" \
    --audio "$AUDIO" > "$out/speech.csv"
```

A physical run additionally uses Yosys 0.71, OpenROAD 26Q4, OpenSTA 3.1,
ngspice 47, NumPy, the local GF180MCU PDK 18519922 and the release's
`artifacts/releases/lean-dec9/inputs/power-profiles.tar.gz`. The default
physical recipe is shared across designs. The strict recipe rebuilds buffer trees
using placement, limits fanout to nine, applies 250 ps uncertainty
and ±5% timing derates, and attempts hold and antenna repair. Each run requires
a new directory. Temporary VCDs are removed after use and the runner checks
for 20 GiB of free disk before expensive steps.

```sh
python3 "$c/flow.py" --route --strict --modes alternate --threads 4 \
    --inputs "$out/panels" --out "$out/strict"
```

Omit `--inputs` for a synthetic switching test. The physical flow maps the
controller and FP32 storage separately. Inspect `metrics.txt`, `drc.rpt`,
`antenna.rpt`, all nine timing reports and `power/*.json`. Timing and
electrical findings are retained for comparison even when a trial fails.
Run without `--modes` to compare all five. Remove `--strict` for the
initial routing recipe. For each mode, `power/scale.json` is the MAC and
SRAM estimate for the same synthetic workload as `priors.json`. The latter
counts the bank alone and includes eight drain clocks at the end.

For the reported alternating route, the local repair reads the strict
SS/max-RC slew report, strengthens failing drivers by one size and adds
an antenna diode. It reopens wires affected by changes and rechecks the
new layout. Use a fresh directory and inspect the reports again.

```sh
export PDK="$PWD/artifacts/pdk-18519922/gf180mcuD"
export SOURCE_BLOCK="$out/strict/alternate" TOP=tile_mac BLOCK_STRICT=1
scripts="$PWD/$c/physical"
mkdir "$out/repaired"
(cd "$out/repaired" && openroad -threads 4 -no_init -exit "$scripts/local.tcl" > route.log)
python3 "$c/measure.py" alternate "$out/repaired" --inputs "$out/panels" \
    --scale "$SOURCE_BLOCK/scale.txt"
```

The two-row bank used the same local repair with a single diode. The
bank replay uses the same 512 updates as the RTL test. Use a new directory
for each layout. For the 32-lane alternating controller, repeat the MAC
repair with `wide` as the design name and the corresponding strict route.
For the four-row bank use `prior4` as the source and run the bank test with
`wide` and `mesh`. For the two-row mesh use `systolic` with the two-row bank.

```sh
export SOURCE_BLOCK="$out/strict/prior2" TOP=prior_bank
mkdir "$out/bank"
(cd "$out/bank" && openroad -threads 3 -no_init -exit "$scripts/local.tcl" > route.log)
python3 "$c/scale.py" alternate "$out/bank"
```

## Reading the estimates

Each workload samples 48 groups of up to four adjacent rows. The latency
model weights the samples by the actual number of K32 panels with each format
and live-row count. The gate replay uses eight full groups per workload,
including one INT4 group per speech model. The stress trace alternates signs
along the rows and columns. None of these traces establishes a worst case.

The release reference in `release_cycles.csv` uses Penzai `ac67ccf` with
the clock-gated Shohin `d52d410` RTL endpoint. It covers speech projections
from the paired host schedule in the ASR experiment (`e068787`), with fixed
position projections cached, and the seven Bonsai block 3 projections at
one, eight and sixteen positions (K128 tiles, weight ping-pong). For each
projection, measure the V3 client's elapsed clocks. Count MAC_RUN and
SCALE_RUN clocks and SRAM grants on the settled low phase. Host grants
during MAC_RUN are tracked separately. All reference outputs matched the
Penzai FP32 CPU reference exactly.

`matched_s` adds the proposed controller's MAC clock difference from the
standalone baseline to the corresponding release time. `replacement_s`
instead replaces the measured MAC_RUN clocks and reserves a clock per
previously overlapping host grant. Both keep the full 23-clock scaler
charge per 16 outputs, including 16 dot transfers. These estimates omit
FPGA and software tensor work, audio decoding and changes to arbitration.

A second row of 16 FP32 priors requires 64 extra bytes if kept in registers.
For a spill sensitivity, `matched_serial_spill_s` charges 16 Bank 3 writes
and 16 reads per extra row per internal K32 boundary. For a projection of
shape M × N × K tiled at TK and row capacity R, the additional grant count
is `(M − ceil(M/R)) × (N/16) × (K/TK) × (TK/32 − 1) × 32`.
This assumes serialized grants with no hiding of loads or stores. It
excludes extra wait cycles for responses. External link bytes stay fixed.
