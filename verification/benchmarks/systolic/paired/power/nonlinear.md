# V2 supply requirements at 25 MHz

Keep the [streamed 16-lane route](../physical/CLOSURE.md). For a new
board, start with **at least 3.320 V at the modeled upstream source under
the low-side assumptions below**. That leaves about 30 mV of margin
at the weakest logic in both tested bursts. Use the models again with the
chosen regulator, switch, PCB and package before setting the output voltage.

| Five clocks at 25 MHz | Applied voltage | Rising phase min | Falling phase min | Core max |
|---|---|---:|---:|---:|
| Stalled write | 3.285 V upstream | 3.02685 | **2.99895** | 3.32984 |
| Stalled write | 3.320 V upstream | 3.05911 | 3.03091 | 3.36532 |
| Five writes | 3.285 V upstream | 3.02164 | 3.00328 | 3.33919 |
| Five writes, aligned inputs | 3.320 V upstream | 3.05395 | 3.03167 | 3.37477 |
| Stalled write | 3.442 V at switch output | 3.17928 | 3.15159 | 3.51925 |
| Five writes | 3.442 V at switch output | 3.17332 | 3.15042 | 3.54134 |

All entries are in volts. The phases span 23 ns high and 17 ns low.
The [eight nonlinear simulations](nonlinear.csv) include two additional
checks of the stalled window. All expected receiver transitions, READY
edges, I/O supply bounds and current checks passed. The 1.25 ps replay
reproduced both core extrema within 0.155 mV using the same observed pad
currents. It checks numerical consistency. Package, workload and
transistor assumptions still need independent validation.

At 3.285 V the stalled case spent 29 ps below 3.0 V. The dip occurred
1.03 ns after the third falling edge at logic near (2687, 1332) µm.
The SRAM minimum was 3.07114 V. Including idle output loads and earlier
READY timing moved the logic floor to 2.99884 V. Using the calibrated
SRAM write waveform instead of the guard raised it to 3.01471 V. Keep
the guard when sizing the supply. Repeating the captured currents
at 3.285 V gave minima of 2.99763 V with stalls and 3.00188 V for five
consecutive writes. At 3.320 V the minima were 3.02957 V with stalls
and 3.03053 V with aligned writes. These are finite model results, with no allowance for unforeseen
board variations or sustained heating.

## What to design into the new board

* Budget worst-case regulation, sag and switching overshoot separately.
  The two voltage fixtures refer to different nodes. They cannot define
  a regulator tolerance range. Check the protection divider, actual switch
  output, mated pins and local die voltage separately. The existing
  [board measurements](../../../../../hardware/boards/bringup.md) explain
  how the feedback and switch-drop terms relate.
* With all 32 inputs aligned, the switch input moved between 3.308 and
  3.337 V. Its output swung from 3.249 to 3.428 V with a passive switch
  model. Check the real switch's reverse current behavior. This simulation
  does not measure the overvoltage divider.
* In the same burst, reducing the modeled capacitor-to-switch loop from
  3 to 1 nH cut the output peak by 8.7 mV. Keeping 3 nH and adding 47 nF
  effective at the output (20 mΩ, 0.5 nH to C201 ground) cut it by 35.3 mV.
  The core floor moved by less than 1 mV in both experiments. These quick
  comparisons hold pad currents fixed. Reserve a close bypass site and
  verify it in the redesigned circuit before choosing the part.
* Keep return loads near 12 pF or less, with a 13 pF worst-case budget
  excluding the pad itself. Recheck the link against the routed board.

## Current density

The 85 °C screen used mean absolute current through drawn metal-1 rails.
The worst modeled burst used 67.81% of the limit. Three standard activity
windows with two SRAM profiles reached 48.69%. An artificial continuous
100 mA logic load reached **99.20%** at a 0.60 µm VDD segment near
(2852, 2078) µm. A trial bridge moved the hot spot and exceeded the limit,
so it was left out. Recheck this row before widening the engine.
This screen covers the core grid. Contact crowding, thermal feedback and
device lifetime remain unqualified.

## Reproduce


Use a writable scratch directory for each routed candidate. Run from the
repository root in the same GF180 shell as the physical build. Set
`POWER_BUILD` to the original synthesis build with its models and rebased
configuration. Set `POWER_LAYOUT` to the repaired route containing the ODB,
DEF, powered netlist, SDC and three extracted SPEFs. Set `POWER_OUT` to a
fresh absolute output directory with at least 40 GiB free. This study needs the local Lean release
archives under `artifacts/releases/lean-dec9`.

```sh
power=verification/benchmarks/systolic/paired/power
export PYTHONPATH="$PWD/verification/electrical/power:$PWD/$power"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
mkdir -p "$POWER_OUT"
python3 verification/electrical/power/models.py --unpack
python3 "$power/rx_loads.py"
python3 "$power/activity.py" q8-step
python3 "$power/activity.py" q8-step --window b1-write-fp
python3 "$power/nonlinear.py" low --bias mixed
python3 "$power/nonlinear.py" raised --bias conditioned --dc 3.320
python3 "$power/nonlinear.py" upper --bias conditioned --dc 3.442
python3 "$power/nonlinear.py" measured --bias mixed --measured
python3 "$power/nonlinear.py" tracked --bias conditioned --tracked
python3 "$power/nonlinear.py" write-lowm625 --case q8-step_b1-write-fp --step 6.25 --minbreak 0.75
python3 "$power/nonlinear.py" write-upper12 --case q8-step_b1-write-fp --dc 3.442 --step 12
python3 "$power/nonlinear.py" aligned12 --case q8-step_b1-write-fp --aligned --dc 3.320 --step 12
python3 "$power/idle.py" > "$POWER_OUT/idle.csv"
for run in low raised write-lowm625 aligned12
do
    python3 "$power/sensitivity.py" "$run"
done
python3 "$power/sensitivity.py" aligned12 --feed
python3 "$power/sensitivity.py" raised --feed
runs="$POWER_OUT/calibration/runs"
python3 "$power/summarize.py" "$runs"/low "$runs"/raised "$runs"/upper \
  "$runs"/measured "$runs"/tracked "$runs"/write-lowm625 \
  "$runs"/write-upper12 "$runs"/aligned12 > "$POWER_OUT/coupled.csv"
```

For a current-density check, recover equal-duration current samples from a
completed run. Use its matching capture name. The last command checks the
drawn metal and needs the filled engineering GDS at
`$POWER_LAYOUT/../backend-final/final/gds/chip_top.gds`.

```sh
pdn=verification/electrical/power
python3 "$power/currents.py" "$runs/raised"
python3 "$pdn/branches.py" q8-step em-raised-5ps
python3 "$pdn/rows.py" q8-step em-raised-5ps
python3 "$pdn/physical.py" q8-step --variants em-raised-5ps
```

The first window selects the busiest five clocks of the Q8 step. The second
prioritizes overlap between incoming writes and the scale pipeline. Launch
timing comes from the existing FPGA and PCB calibration. The artificial
aligned case moves every data input to 4 ns before the falling clock.
`--lead` adds the previous read clock to the stalled window when its bus,
SRAM and clock activity match the captured pattern. The summary excludes
this extra clock from the five-cycle core score. Columns ending in `_all`
include startup. Run `--report` with the same experiment name to verify an
existing trace.

For the stress feed, `U12_5` and `U12_6` are the switch input and output
relative to the SPICE reference. `feedback` is the voltage across the buck
feedback divider, V(R200.1) − V(R201.2). `F_minus_D` subtracts the instantaneous
drop V(U12.5) − V(U12.6) before measuring extrema. These signals do not
measure the R210/R211 overvoltage divider. The separate high case fixes
U12.6 at 3.442 V and omits the upstream network.

## Model and limits

* The solver retains 16 supply wires, 32 data wires and the clock, with all
  1,176 mutual terms. When READY toggles, its extracted output driver, route,
  receiver and a 50th coupled wire bring the total to 1,225 terms. Receiver
  loads use the candidate's FF/min extracted capacitance. READY follows the
  digital pad event (+2 ns from the re-centered register clock) with the
  calibrated driver ramp. The original board, I/O ring, socket, fixed-rail
  TI drivers and CoB stay in the circuit.
* The extracted pad transistors and six core terminals exchange current and
  voltage throughout the transient. Logic and SRAM draw prescribed currents.
  The high-capacitance SRAM profile uses early arrival. The guard scales logic,
  register and clock currents by 1.10 and hot-metal resistance by 1.28.
* Low-source cases use the stress feed before the switch, long 20 µm gold
  wires and slow launches. Switching charge scales with the source relative
  to 3.285 V. The high case applies 3.442 V directly at the switch output,
  with 25 µm copper, fast launches and the release's 1.04303 charge factor.
  The two source voltages refer to different circuit nodes. The VDD coil,
  extracted board copper and switch sum to 102.91 mΩ in the stress feed.
* We set an 8 ps maximum step in stock ngspice 47. `--bias conditioned` tries
  10 GΩ numerical shunts first. The dense five-write windows use 12 ps
  steps, except the 3.285 V routed case at 6.25 ps with 0.75 ps minimum
  breakpoint separation. Earlier dense-write attempts at 8 and 10 ps and the
  12 ps low-source attempt ended with timestep underflow. Use a fresh name
  when retrying. Only completed traces belong in the summary. Each run
  records the shunt, diode gmin and rejected startup attempts. The low-side
  feed must reach DC equilibrium within 20 µV across both upstream capacitor
  branches. An independent 1.25 ps grid replay uses the observed currents
  without additional shunts.
  Both core extrema must agree within 0.35 mV. The scripts also check all
  expected crossings, receiver levels, moving input limits, current balance
  and I/O supply limits. Compare core minima and maxima against 3.0–3.6 V
  separately. A completed simulation can still show a voltage violation.
* These finite bursts do not qualify a new board, a regulator, sustained
  activity, startup transients, an assembled package or silicon.

## Sensitivities

* Quiet outputs retain their AC loads. The captured return byte stays at
  `0x52` and READY stays high for all five consecutive writes. `idle.py`
  estimates [the DC effect](idle.csv) at every probe with the supply and I/O
  ring. Each high output draws 3.63 V / 9.9 kΩ to motherboard ground, a
  conservative estimate for the 10 kΩ, 1% pulls RN21–RN23. It excludes pad leakage and
  dynamic behavior. `--tracked` adds 9.9 kΩ to each quiet high from its
  local I/O supply, and commands dynamic READY from early TT STA arrival
  at the pad input (+1.716 ns rise and +1.645 ns fall on the selected route).
  It uses the same driver ramp as the base run.
* `--measured` replaces the active bank 1 write envelope with a previously
  characterized byte waveform, shifted to the new route's clock while
  preserving charge. It holds other loads fixed. It does not resimulate
  the SRAM transistors for the V2 workload.
* `sensitivity.py` checks steady repetition under fixed recorded pad currents
  by solving the periodic linear grid, package and source. It compares a
  four-clock repeating Q8 step (two clocks for uninterrupted writes) with
  the same cold replay. It verifies that the extra captured cycle has the
  same commands and current profile as the initial clock. Inspect the time
  of any new minimum for current discontinuities at the replay boundary.
  This sensitivity does not extend nonlinear feedback beyond 200 ns.
* For a same-route startup comparison use `cold --bias mixed` and
  `warm --bias conditioned --lead`. The extra cycle matches the preceding
  command and clock enables. Its modeled current is borrowed from a read
  cycle within the capture. Keep separate output roots for different
  physical candidates.
