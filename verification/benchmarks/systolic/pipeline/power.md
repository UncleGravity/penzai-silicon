# Pipeline supply checks

The 25 MHz timing results assume the core stays within the characterized
3.000–3.600 V range. The supply tests check this assumption independently.
We use 30 mV of additional headroom at the lower limit as a design goal.
The I/O supply screen is 3.000–3.630 V. Results are simulations for
a future carrier with the existing chip-on-board module.

## Energy per tile

An 8 × 32 output tile with K=256 runs alongside a 4 KiB host write.
The activity interval starts at RUN and ends at WAIT. Energy includes
clock, logic and SRAM at nominal voltage, taking the larger of two
SRAM estimates. The figures exclude the pads, FPGA and regulators.

| Format | Schedule | Time (µs) | SRAM grants | Energy (µJ) | Mean power (mW) |
|---|---|---:|---:|---:|---:|
| Q2 | sync | 330.24 | 6,720 | 33.91 | 102.7 |
| Q2 | fast | 233.00 | 4,928 | 30.68 | 131.7 |
| Q2 | guard | 233.00 | 4,928 | 29.44 | 126.3 |
| Q2 | fast2 | 194.36 | 4,928 | 27.85 | 143.3 |
| Q4 | sync | 438.16 | 8,768 | 47.36 | 108.1 |
| Q4 | fast | 320.36 | 6,976 | 41.54 | 129.7 |
| Q4 | guard | 320.36 | 6,976 | 40.09 | 125.1 |
| Q4 | fast2 | 277.04 | 6,976 | 38.53 | 139.1 |

The extra local row avoids seven intermediate read/write pairs of 16
partial sums for each of eight panels. That saves 1,792 accesses in
either format. Energy falls by 9.5–12.3% on the [single-read
pipeline](single-energy.csv) and about 18% with [paired reads](energy.csv).
[Separating the snapshot clock](guard-energy.csv) saves another 4.1%
on Q2 and 3.5% on Q4 at unchanged latency. All three faster schedules
draw more power on average than the [synchronous reference](../dual/energy.csv).

## Power delivery

* The shared rail uses the [board study](../dual/README.md#power-delivery)
  endpoints of 3.33320 and 3.38680 V before the inductor. We also retain
  the 3.285 V stress comparison.
* The split model puts 3.440 V on the three core contacts at J1 (9, 46,
  62) and 3.300 V on the five I/O contacts (11, 19, 24, 44, 54), with a
  **total** ±0.5% source allowance. Each regulator has a copy of the
  upstream passive network and supply plane, leaving unused positive
  contacts open. Both share the original ground, bond coupling, socket
  and module bypass network. This assumes a redesigned carrier.
* Low uses the high-inductance 20 µm gold-wire estimate. High uses the
  25 µm copper estimate. These combinations bracket specific risks.
  They do not exhaust all manufacturing or regulator combinations.

The [shared](rails.csv) and [split](split.csv) screens use 5 ps steps,
two SRAM current profiles and both early and late bank clock bounds.
The additional aligned Q8 screens use the high-capacitance early profile.
Each five-cycle window comes from powered gate simulation. Logic and
register currents have a 10% guard. Metal resistance is scaled by 1.28.
The input current screen includes four measured supply sensitivities.
The [transistor simulations](nonlinear.csv) replace that approximation
with live pad and package models and independently replay the measured
currents at 1.25 ps. If the extrema disagree by 0.35 mV or more, the
independent integration repeats at 0.625 ps with the same acceptance
limit. Both results are retained. The internal logic and SRAM still use prescribed
current pulses. The [current-density checks](current.csv) use 200 ns
averages of absolute current through routed metal and vias at 85 °C.
They do not predict sustained die temperature or lifetime.

## Dual-read limits

Eight detailed [input and write windows](nonlinear.csv) passed DC,
current balance, logic crossings and the independent replay, with a
maximum difference of 0.208 mV in core extrema. The worst metal screen
was 76.05% of the 85 °C current limit on M1 ground during Q2. The voltage
range still fails at **both ends**.

| Supply and workload | Core minimum | Core maximum |
|---|---:|---:|
| Shared low, Q8 with paired reads | 2.902 V | 3.401 V |
| Split low, Q8 with paired reads | 2.978 V | 3.492 V |
| Split low, Q8 readback | 2.956 V | 3.488 V |
| Split high, Q8 write and scale | 3.032 V | 3.592 V |
| Split high, Q2 with paired reads | 3.022 V | 3.606 V |

The Q8 paired-read windows compare the same cycle and SRAM current
profile. The split regulator improves the core minimum by 77 mV. The
Q2 peak already exceeds 3.600 V by 6 mV, leaving no room to solve the
lower limit by increasing that setpoint. The 5 ps reduced screen shows
the same issue, peaking at 3.611 V. These are local voltage extrema
over the mesh. The maximum and minimum can occur at different sites.

On fast2 the [Q8 readback](return-replay.md) consumes two SRAM reads
while both compute rows and the scaler run. The local core voltage
reaches 2.956 V and an SRAM terminal reaches 2.978 V, even on separate
regulators. The dip precedes output switching by about 80 ns. A
reduced replay attributes about 26 mV to the source and module path,
250 mV to the bond wires and 189 mV to on-die distribution. Those
contributions include the return path. Improving the first portion
alone cannot supply the missing 44 mV.

The early clock bound groups the four bytes of each SRAM bank at
their earliest arrival. Applying the individual routed byte offsets
in a separate exploratory check gave 2.982 V for the earliest slow
corner byte arrivals relative to the latest register, and 3.006 V for
typical midpoints relative to the median register midpoint. The test
shifted the same profile A current pulses with other loads fixed. The size of this uncertainty is
material. The calculation does not predict a specific silicon failure.

## Single-read limits

On the same readback, [fast](one-return.csv) raises the minimum from
2.956 V to **3.035 V**. A write to bank 1 during a scale update becomes
critical. The [shared source](single-rails.csv) still dips to 2.935 V
at its low endpoint. Separate sources help, but the accuracy of the
current model matters within a few millivolts of the limits.

| Split supply at 3.44 V ±0.5% | Minimum | Maximum |
|---|---:|---:|
| [Paired supply endpoints, mean switching](single-split.csv) | 3.0135 V | 3.5956 V |
| [Independent sources and wires, mean switching](single-corners.csv) | 3.0119 V | 3.5956 V |
| [Selected bursts with per-cycle switching](single-cycle.csv) | 3.0100 V | 3.6067 V |
| [Per-cycle Q8 write with live receiver and package feedback](single-nonlinear.csv) | **3.0015 V** | **3.6074 V** |

The detailed model gives an 8.5 mV lower minimum than the per-cycle
screen. Lowering the source to 3.43 V leaves only 1.25 mV in that
screen, less than the model discrepancy. The metal and via [current
screen](single-current.csv) reaches 66.54% of the 85 °C limit on M1
ground. A passing current-density test does not rule out a brief dip.

## Dedicated snapshot clock

In the [selected per-cycle tests](guard-cycle.csv), giving the handoff
registers their own clock improves the minimum after the rising edge by
18 mV and reduces the highest peak by 18 mV. The minimum after the
falling edge drops by 2 mV. In the reduced model the lowest point
moves to the fifth clock, when the metadata clock is already off. Saving energy over a tile helps the average more than the
deepest dip. The Q8 write uses the same clocks 534–538 in both layouts.
The separately ranked metadata window moves from 1116 to 1120.

| Guard core source | Rising minimum | Falling minimum | Highest peak |
|---|---:|---:|---:|
| 3.430 V ±0.5% | 3.059 V | 2.999 V | 3.578 V |
| 3.440 V ±0.5% | 3.068 V | 3.008 V | 3.589 V |
| 3.446 V ±0.5% | 3.074 V | 3.013 V | 3.595 V |
| 3.4625 V ±0.1% | 3.101 V | 3.040 V | 3.598 V |

These [source sensitivities](guard-source.csv) cover the same five
windows at four selected combinations each. The I/O source keeps its
±0.5% allowance. The last setting is a sensitivity test. It would
require only ±3.46 mV of **total** error and leave just 2.3 mV at the
upper limit. No regulator or board has demonstrated this.

The [312 independent tests](guard-corners.csv) with mean switching
span 3.0073–3.5756 V. For comparison the original [shared rail](guard-rails.csv)
dips to 2.9310 V, and the [paired endpoints](guard-split.csv) on separate
supplies reach 3.0088 V. The [Q8 readback](guard-return.csv) with live
output drivers reaches 3.0253 V, which is 9.4 mV lower than `fast`.

The [detailed package simulation](guard-nonlinear.csv) puts the worst
point on the **third falling edge**, at 113.847 ns. On that clock the
host writes bank 1 while the first compute row, metadata and scaler
are active. The second row and the snapshot clock are off. At 3.440 V
nominal the dip reaches 2.99938 V for about 15 ps below 3 V. The
independent grid replay gives 2.99972 V. The size of this dip is smaller
than the uncertainty in the package model.

| Core source, ±0.5% | Detailed Q8 write minimum | Detailed Q8 write maximum |
|---|---:|---:|
| 3.440 V | 2.99938 V | 3.58835 V |
| 3.446 V | 3.00461 V | 3.59553 V |

The maximum at 3.440 V repeats the original routed-launch case. Both
3.446 V tests use aligned launches with the copper fixture and upper I/O
source. The wider 64-case Q8 screen at 3.446 V gives 3.01331–3.59585 V.
Its highest peak uses the lower I/O endpoint and an alternate SRAM
profile, about 1 mV above its prediction for the detailed test.
The [metal and via screen](guard-current.csv) reaches 65.96% of the
85 °C limit on M1 supply metal.

**Use 3.446 V as a simulation point only.** The two detailed tests
leave about 4.5 mV of headroom. The model spread is larger. The [matched schedule and clock tests](../schedule/README.md)
compare the same burst with deferred host writes, then check newly active
windows and readback. The low-point target is 3.030 V with no peak
above 3.600 V.

## Receiver damping

In [matched fast2 return simulations](damping.md), 68 Ω on the eight data
lines kept the inputs above −0.145 V, including targeted 1% variations.
The original 47 Ω minimum was −0.379 V. Delay at the receiving thresholds
increased by at most 0.166 ns. Start the new carrier with 68 Ω and
recheck it after routing. No board files changed.

## Reproduce the dual-read measurements

Use the [physical build](physical.md) and [package prerequisites](../paired/power/nonlinear.md).
The local model archives must be available. Run from the repository
root with the pinned physical shell and a fresh power directory.
The shell script and Python checks use assertions.

```bash
d=verification/benchmarks/systolic/dual
p=verification/benchmarks/systolic/pipeline
export POWER_BUILD="$b" POWER_LAYOUT="$layout" POWER_OUT="$work/power"
export PYTHONPATH="$PWD/verification/electrical/power:$PWD/$d/../paired/power:$PWD/hardware/targets/gf180-asic/profile2-fp32"
for phase in capture screen feedback split; do
    bash "$d/power.sh" "$phase" --pipeline
done
python3 "$p/power_summary.py" "$POWER_OUT" "$work/tables"
```

Follow the [return instructions](return-replay.md) for the output tests.
A passing solver check establishes numerical agreement. Inspect voltage
and receiver ranges separately.

## Reproduce the single-read measurements

Use a fresh directory per layout. Set the physical environment above
to that build before capturing. Set `schedule=fast` for the combined
clock or `schedule=guard` for the dedicated snapshot clock.

```bash
case "$schedule" in
    fast) option=--single ;;
    guard) option=--guard ;;
    *) exit 2 ;;
esac
export POWER_OUT="$work/$schedule-power"
for phase in capture screen split; do
    bash "$d/power.sh" "$phase" "$option"
done
python3 "$p/power_summary.py" "$POWER_OUT" "$work/tables" "$option"
```

Run the [readback sequence](return-replay.md) before filling in the
opposite wire and source combinations. The full grid has eight workload
windows, eight combinations of wire, core and I/O sources, and four to
eight SRAM and launch choices per window. The total is 312 tests.

```bash
python3 "$p/independent_rails.py" --run q8-step q8-step_b1-write-fp \
    q8-step_b1-write-mac q2_tile256 q2_tile256_b0-read-mac \
    q4_tile256 q4_tile256_b0-read-mac q8-readback
python3 "$p/independent_rails.py" > "$work/$schedule-corners.csv"
```

## Test for peaks hidden by averaging

The standard screen repeats the mean switching pulse over five clocks.
A second pass puts each cell's energy in the cycles where its output
changed in the powered simulation. The average waveform must reproduce
the original pulse at every 5 ps sample. SRAM currents, register model
and clock masks stay fixed. This checks for concentrated activity within
a burst. It cannot resolve unmodeled glitches.

For each window, check the low and high core sources with both I/O
endpoints. Use aligned host launches for three Q8 cases and routed
launches for the fourth. The `cycle-min` and `cycle-max` runs in the
split phase repeat two of the Q8 write cases in ngspice, with the
same cycle-specific waveforms and a separate current replay. For
`guard`, the additional `trim-min` and `trim-max` cases use the
3.446 V ±0.5% endpoints and aligned launches.

```bash
pw=verification/benchmarks/systolic/paired/power
cases=(q8-step_b1-write-fp q8-step_meta-fp-mac
       q2_tile256_meta-fp-mac q4_tile256_meta-fp-mac)
for q in q8-step q2 q4; do
    python3 "$pw/activity.py" "$q" --window meta-fp-mac
done
if [[ $schedule == guard ]]; then
    python3 "$pw/activity.py" q8-step --window b1-write-snapshot
    cases+=(q8-step_b1-write-snapshot)
fi
for dc in 3.44 3.43; do
    python3 "$p/cycle_power.py" "${cases[@]}" --core "$dc" --out "$work/$schedule-$dc"
done
```


For the dedicated clock, check the narrower voltage range and expand
the Q8 write to every modeled choice of wire material, core and I/O
voltage, skew, SRAM profile and bank clock bound.

```bash
python3 "$p/cycle_power.py" "${cases[@]}" --core 3.446 --out "$work/guard-3446"
python3 "$p/cycle_power.py" "${cases[@]}" --core 3.4625 --tolerance-pct 0.1 --out "$work/guard-tight"
python3 "$p/cycle_power.py" q8-step_b1-write-fp --core 3.446 --grid --out "$work/guard-grid"
```
