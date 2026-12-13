# Implementing the 32-lane prototypes

## Simultaneous rows (`sync`)

The two rows share a rising edge. A fourth clock gate enables the second
row for paired work. The die, pads, 16 SRAM macros, power grid and timing
constraints match the streamed design. The routed logic occupies 1.02576 mm²,
including buffers and antenna diodes, excluding SRAM, I/O, taps and fillers.

Each site list targets one exact routed DEF. The script checks its hash
before it reclaims filler sites and reroutes the affected nets.

| List | Physical change | OpenROAD antenna nets after repair |
|---|---|---:|
| `sync-1.tcl` | Upsize five slow drivers, delay 28 fast data endpoints, split two full branches, add local antenna diodes and rebalance the two clock branches below. | 16 |
| `sync-2.tcl` | Upsize two remaining slow drivers and protect 16 affected nets with 19 diodes. | 1 |
| `sync-3.tcl` | Add a diode near the last affected input on `_12655_`. | 0 |

The first route had 184 antenna nets. One META clock sink was 1.23 mm
from its driver. A sibling buffer on the same parent now drives that sink
locally. Two FP leaves under one parent exchanged a sink each to shorten
a long branch and allow removal of an excess diode. All 4,829 clock endpoints
retain their clock source, buffer depth and drive sequence.

At 25 MHz all nine extracted corners pass. Worst setup is +6.550 ns,
hold +85.3 ps, clock-gating hold +1.214 ns and pulse-width slack +10.589 ns.
OpenROAD reports zero routing, antenna, internal electrical or fanout
violations and all four supply nets connected. The 5 pF pin fixture passes
with forward setup/hold of +13.86/+15.52 ns and return setup/hold of
+14.83/+5.63 ns. Actual board flight time and loading need separate checks.

## Staggered rows (`phased`)

The second row captures operands at the rising edge and updates its
accumulators at the falling edge. The first route had 157 antenna nets.
`phased-1.tcl` adds a sibling clock buffer on the same parent for three
nearby sinks, increases drive, inserts short data delays and places antenna
diodes. `phased-2.tcl` protects the remaining 15 nets with 18 diodes.

The result has 1.018992 mm² of logic, +5.712 ns setup, +78.6 ps hold,
+0.743 ns clock-gating hold and +10.468 ns pulse-width slack. Forward
setup/hold is +16.69/+15.38 ns and return setup/hold +15.80/+5.20 ns
with the same 5 pF fixture. Both layouts pass the same nine-corner checks.

## Replay

Run from the repository root in the pinned GF180MCU D physical shell with
PDK `18519922`. Use OpenROAD 26Q4 for Tcl steps and the LibreLane-supplied
OpenROAD Python adapter for `-python` steps. Start with at least 40 GiB free.
A different DEF hash requires fresh placement of the local fixes.

```sh
set -eu
dual=verification/benchmarks/systolic/dual
mode=sync  # or phased
steps="second third"
if [ "$mode" = sync ]; then steps="$steps fourth"; fi
scratch=$(mktemp -d)
build="$scratch/run"
engine=$(python3 "$dual/stage.py" "$mode" "$scratch/src")
python3 "$dual/route32.py" --engine "$engine" --build "$build"
python3 "$dual/finish32.py" --build "$build"
layout="$build/first"
i=1
for name in $steps
do
  python3 "$dual/local32.py" --build "$build" --source "$layout" \
    --out "$build/$name" --sites "$dual/$mode-$i.tcl"
  layout="$build/$name"
  i=$((i+1))
done
python3 "$dual/check32.py" --build "$build" --layout "$layout"
python3 hardware/targets/gf180-asic/profile2-fp32/backend_signoff.py \
  --build "$build" --layout "$layout" --to KLayout.StreamOut
```

[Source hashes](sources.csv) identify each measured DEF and powered netlist.
The GDS in `$build/backend-final/final/gds/chip_top.gds` is an engineering
view for metal-width analysis. This command stops before XOR, foundry
rule checks, fill, LVS and wafer.space precheck.
