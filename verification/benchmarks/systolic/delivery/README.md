# Power delivery for the 32-lane pipeline

For the implemented clock gates, see the [routed comparison](banked/README.md).
It covers the same 32-lane schedule, two filler choices and a conservative
single-row mode.

This is a sensitivity study on the [routed Guard layout](../pipeline/physical.md)
at 25 MHz. The target at logic and SRAM is 3.030–3.600 V. That includes
30 mV above the 3.000 V lower timing corner. The highest voltage across any
of the three supply pairs at the die is an additional diagnostic. These
screens cannot establish a safe regulator setting for a physical board.

## What causes the dip?

At the worst write instant in the fitted model, the source is 3.42877 V.
The [voltage breakdown](drops.csv) uses the average of the three core
supply and return pairs at each boundary. Voltages in the comparison tables are in volts.

| Path to the weakest point | Voltage lost at 193.84 ns |
|---|---:|
| Source to the chip-on-board bond fingers, including the socket | 44 mV |
| Bond wires | 200 mV |
| On-die grid | 141 mV |

The local supply is 3.194 V and the local ground rises to 0.150 V, leaving
3.044 V for the logic. The wire and grid terms include transient effects.
A lower resistance can also reduce damping and make the opposite peak worse.

## Matched comparisons

The core source is 3.446 V ±0.5% before the inductor. I/O uses its own
3.300 V ±0.5% source on a proposed carrier. Grounds remain shared. Each
row covers the same two five-cycle Q8 bursts at both ends of the core range.
The table uses the fitted model, 1.28× extracted metal resistance and the
original guarded current waveforms except for the named change.

| Change | Write min | Readback min | Core max | Die pair max |
|---|---:|---:|---:|---:|
| Unchanged | 3.0437 | 3.0621 | 3.5577 | 3.5727 |
| Half the switch resistance and loop inductance | 3.0449 | 3.0636 | 3.5588 | 3.5738 |
| 25% less inductance on the six core bonds | 3.0516 | 3.0651 | 3.5355 | 3.5483 |
| 20% less grid resistance | 3.0574 | 3.0779 | 3.5748 | 3.5863 |
| Scaler clock 350 ps earlier | 3.0842 | 3.0702 | 3.5549 | 3.5694 |
| Two separately clocked rows | 3.0922 | 3.0678 | 3.5567 | 3.5715 |
| Eight separately clocked groups | 3.1074 | 3.0709 | 3.5560 | 3.5707 |
| Small fillers throughout | 3.0898 | 3.0664 | 3.5636 | 3.5775 |
| Eight groups and small fillers | 3.1401 | 3.0738 | 3.5618 | 3.5755 |

The carrier test changes 45 to 22.5 mΩ and 1 to 0.5 nH on both feeds.
It preserves the socket, board copper, bypass capacitors and package.
Changing bond inductance is a package sensitivity. It scales the mutual
terms consistently and holds wire resistance fixed. In the fixed model,
placing 20 pF near the two dips gains 8.4 mV on writes versus 3.4 mV
spread across the die. Both gain less than 2 mV on readback.

### Which clocks could turn off?

The [write logic](../../../../hardware/ip/accelerator/pipeline/scale_accumulate.sv)
selects one word among 32. The mapped design has 1,024 storage registers
among 1,678 scaler registers. In each captured cycle one partner word
changes. With eight groups of four words, 896 registers could keep their
clocks off. At 3.3 V, the saved internal clock energy corresponds to
5.39 mW during this burst before the 10% current guard. A two-row split
saves 3.08 mW.

[Register replay](registers.py) reconstructs the original waveform from the
powered gate trace, clock arrivals and 3.3 V transistor simulation. It
checks the reconstruction before removing the inactive clocks. The
arithmetic, switching energy, distribution tree, placement and cycles stay
fixed. Real gate control, routing, reset and clock skew require a routed
prototype, functional checks and fresh timing analysis.

### Why the capacitor model matters

The original model uses a fixed capacitance at 1 GHz. Its unchanged write
and readback minima are 3.0134 and 3.0172 V. With eight groups they become
3.0800 and 3.0259 V. At unscaled grid resistance the gated core can peak
at 3.6150 V. Checking only the high-resistance grid hides this overshoot.

The fitted model replaces just the filler contribution with two passive
series RC branches plus a capacitor. [Magic extraction and ngspice](characterize.py)
cover three cell sizes, 30 frequencies from 1 MHz to 10 GHz and 60 process,
temperature and bias combinations. The reference is FF at 85 °C and
3.2 V. Logic and SRAM capacitance retain the original approximation.

Splitting every 8- and 16-site capacitor into 4-site cells at the same
locations increases the filler count from 41,474 to 90,869. At 1 GHz,
their estimated capacitance rises from 380 to 734 pF. They can supply less
capacitance at lower frequencies. On readback the swap gains 26 mV in the
fixed model and 4 mV in the fitted model. Cell abutment, metal access,
density, leakage and design rules still need a real fill pass.

## Can the combination meet the target?

At 3.446 V, the detailed readback model gives 3.0163 V on the
[original burst](../schedule/return-spice.csv) and 3.0249 V with eight
groups using the mapped clocks. The swap to small fillers alone reaches
3.0428 V. The fitted model is much less sensitive to that swap. At the
fast filler corner the swap even **reduces** the unchanged readback
minimum from 3.0730 to 3.0659 V.

Try eight groups and the smaller cells together at a nominal 3.430 V.
Reducing the source by 16 mV makes space for overshoot on the lower
resistance grid. Each row below covers 64 cases, combining the two
workloads, both source endpoints, two wire configurations, four SRAM
profiles and two grid resistances.

| Filler model | Write min | Readback min | Core max | Die pair max |
|---|---:|---:|---:|---:|
| Fixed | 3.0864 | 3.0374 | 3.5801 | 3.5895 |
| Frequency dependent | 3.0985 | 3.0596 | 3.5643 | 3.5741 |

The limiting fixed-model case uses gold wires, high grid resistance and
an early weight read. With the detailed pad circuit that burst reaches
**3.0367 V** at 52.09 ns, only 6.7 mV above the target. Both models use
the same prescribed core currents. Regulator excursions, untested bursts
or the new clock tree could consume that margin.

The [physical comparison](banked/README.md) splits the existing capacitor
strips into smaller cells on the same signal route. Use the measured clock
activity there in preference to the estimates in this table.

## Detailed write cross-check

The detailed write bursts retain the original 3.446 V setting and
high-resistance grid. The [control](../schedule/schedule-spice.csv) and
[alternative runs](spice.csv) use identical load windows.

| Change | Core minimum | Core maximum | Maximum replay error |
|---|---:|---:|---:|
| Unchanged | 3.0046 V | 3.5955 V | 0.344 mV |
| Eight groups, aggregate estimate | 3.0777 V | 3.5927 V | 0.226 mV |
| Small fillers | 3.0609 V | 3.5786 V | 0.268 mV |

The write minimum improves by 73 mV with the aggregate clock estimate,
but one die feed pair still peaks at 3.6059 V. The detailed low-source
readback is 3.0261 V with this estimate and 3.0249 V with mapped pulses.
The combined 3.430 V detailed check covers the limiting readback only.
Its write and high-end estimates still come from the reduced model.

## Reading the results

- [Voltage envelopes](comparison.csv) list volts. `wlo` and `whi` are the
  write endpoints with copper wires and aligned inputs, SRAM profile 2.
  `rlo` uses gold and `rhi` uses copper with fast data launches, profile 0.
  In the wider scans, the suffix gives wire, SRAM profile and grid. Profiles
  0/1 and 2/3 use early/late timing for two capacitance models. Gold writes
  use low I/O and routed launch offsets. Copper writes use high I/O.
  Read I/O follows the low or high source. These are selected stress cases.
- `base` uses extracted grid resistance and `hot` uses 1.28×. `static`
  uses fixed fillers, `fitted` uses their measured frequency response.
  `fast-fill` and `slow-fill` change only the filler model to FF at −40 °C
  and 3.6 V or SS at 125 °C and 3.0 V. `lower` uses a 3.430 V source.
- `rows` and `groups` scale the aggregate register current by estimated
  savings. `mapped` subtracts individual inactive clock pulses. Only
  `cts` gives partial credit for downstream tree savings. `advance` moves
  both scaler edges 350 ps earlier. `bond`, `board` and `grid` numbers are
  percentages of the original values. `fill4` and `both-mapped` use the
  smaller cells. Partial additions are in pF.
- [Detailed bursts](spice.csv) use nonlinear pad circuits and the fixed
  filler model. The high and low writes use 12 ps maximum steps. Reads use
  10 ps. The `both-lower` run tests the low endpoint of 3.430 V. Writes
  also require independent replay of 50 wire currents within 0.35 mV.
  Reads check levels and crossings at 11 receivers. The roughly
  −0.35 to −0.36 V receiver undershoot still needs a [termination review](../pipeline/damping.md).
  The pad runs do not validate the fitted capacitance or the new board.

## Reproduce

Use the default Nix shell at the repository root. This needs the local
Guard archive with its original SHA256SUMS, the Lean calibration inputs,
the pinned PDK and at least 30 GiB free. The public source tree alone
supports the small numerical tests below. Keep assertions enabled. Use a
new scratch directory so a failed burst cannot replace an older result.

```sh
u=verification/benchmarks/systolic
d=$u/delivery
python3 "$d/test_delivery.py"
work=$(mktemp -d)
export POWER_BUILD="$PWD/build/asic/shohin-v2-pipeline-guard"
export POWER_INPUTS="$PWD/artifacts/releases/lean-dec9/inputs"
export POWER_LAYOUT="$POWER_BUILD/fifth" POWER_OUT="$work/fixtures"
export PYTHONPATH="$PWD/$u/schedule:$PWD/$u/pipeline:$PWD/$u/dual:$PWD/verification/electrical/power:$PWD/$u/paired/power:$PWD/hardware/targets/gf180-asic/profile2-fp32"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python3 "$u/paired/power/supply.py" init
python3 "$d/rails.py" prepare
python3 "$d/characterize.py"
```

For one comparison run `python3 "$d/rails.py" fitted --endpoint wlo --out "$work"`.
Use a fresh output path for the full study.

```sh
results="$work/all"
for ep in wlo whi rlo rhi
do
  for mode in static fitted lower lower-static slow-fill fast-fill
  do
    python3 "$d/rails.py" "$mode" --endpoint "$ep" --out "$results"
    python3 "$d/rails.py" "mapped-$mode" --endpoint "$ep" --out "$results"
  done
  for mode in corners lower-corners lower-static-corners
  do
    python3 "$d/rails.py" "$mode" --endpoint "$ep" --out "$results"
  done
  python3 "$d/rail_spice.py" "$ep" fill4 --out "$results/live"
done
for ep in wlo whi rlo
do
  python3 "$d/rail_spice.py" "$ep" groups --out "$results/live"
done
for trial in groups-fill groups-mapped both-lower
do
  python3 "$d/rail_spice.py" rlo "$trial" --out "$results/live"
done
python3 "$d/summarize.py" "$results"
```
