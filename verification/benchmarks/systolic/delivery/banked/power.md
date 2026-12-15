# Banked accumulator power replay

Start with a routed two-row design and its nine extracted timing corners.
The reference is original Guard. The banked capture uses the real gated
clock tree. No assumed per-gate savings are applied. Each gate's observed
pulse count and the placed registers on that branch determine its current.

The proposed carrier supplies 3.430 V core and 3.300 V I/O before the
inductors, each with ±0.5% total error. Both models use the same package,
bypass, 85 °C wire resistance, measured I/O pulses, routed power grid,
guarded logic currents and four SRAM current traces. The write screen pairs
gold wires with routed launches and low I/O, copper with aligned launches
and high I/O. Readback uses the return register paths at fast/minimum RC.

- `control` uses the actual mixed fillers. `fill4` redistributes only filler
  capacitance. Check every occupied zone against the split DEF and verify
  unchanged functional geometry separately.
- `fixed` uses 1 GHz capacitance. `fit` uses a two-pole frequency response.
  The separate abutted-row sensitivity uses 64-site rows simulated in SPICE.
- The reduced screen iterates the pad input response against the solved
  rails. The live readback check runs ngspice with transistor-level pads
  and the same distributed core currents. Both retain prescribed logic
  and SRAM currents. They do not model regulator control dynamics or the
  temperature of a physical board.

## Reproduce

Use the project's Nix shell, non-public Lean calibration inputs, pinned PDK,
and fresh output directories. Set `POWER_BUILD` to the directory containing
`resolved-config.json`, `POWER_LAYOUT` to its selected route, and `REFILL_DEF`
to the matching small-filler DEF. Keep Python assertions enabled.

```sh
u="$PWD/verification/benchmarks/systolic"
b="$u/paired/power"
d="$u/delivery/banked"
export PYTHONPATH="$u/delivery:$u/schedule:$u/pipeline:$u/dual:$PWD/verification/electrical/power:$b:$PWD/hardware/targets/gf180-asic/profile2-fp32"
export POWER_INPUTS="$PWD/artifacts/releases/lean-dec9/inputs"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
root=$(mktemp -d)
work="$root/banked"
export POWER_OUT="$work/normal" SLOW_MODE=normal
python3 "$b/supply.py" init
python3 "$b/rx_loads.py"
python3 "$b/activity.py" q8-step
python3 "$b/activity.py" q8-step --window b1-write-fp
python3 "$b/activity.py" q8-readback
python3 "$d/scan.py" r --paths
python3 "$d/abut.py" "$REFILL_DEF"
python3 "$d/scan.py" rw
python3 "$d/scan.py" w --peak --quick
python3 "$d/read_spice.py" fill4
python3 "$d/read_spice.py" control
```

Run the original [Guard fixture](../README.md) at the same bias.
The archive includes the two matched captures. Recapture the highest
toggle interval separately. Use `--baseline` only for archived capture
data and omit it for the fresh interval.

```sh
(
  export POWER_OUT="$root/guard/normal"
  export POWER_BUILD="$PWD/build/asic/shohin-v2-pipeline-guard"
  export POWER_LAYOUT="$POWER_BUILD/fifth"
  python3 "$b/supply.py" init
  python3 "$u/delivery/rails.py" prepare
  python3 "$d/scan.py" rw --baseline
  python3 "$b/activity.py" q8-step
  python3 "$d/scan.py" w --peak --quick
  for trial in control-lower fill4-lower
  do
    python3 "$u/delivery/rail_spice.py" rlo "$trial" --out "$POWER_OUT/live"
  done
)
```

`--quick` selects three endpoints per workload. To select one use
`--only rlo-Au-0-hot`. Each completed case writes `checked.json`.
Resume only with unchanged inputs and settings.

## Conservative mode

A single row uses 16 active lanes. The host loads memory before RUN and
waits before transferring again. The powered bench drives a real 80 ns
period with 43 ns high. It verifies four RUN/WAIT pairs and the final tile.
The cold check starts at reset with no compute primer and verifies the
single-row result and clock counts. The independent transfer measurements
each use one completed single-row tile before capturing the bus.

For compute power only, first run one two-row tile outside the measured
window. This is a simulation aid. Unwritten second-row registers in a
cold single-row gate simulation can drive X transitions inside disabled
logic. OpenSTA assigns those transitions power but no edge polarity can
be recovered for them. The primer sets those payloads through the normal
interface. It is not needed for operation. The measured single-row window
must have no scalar X transitions, and the second MAC row and its four
accumulator clocks must remain silent throughout the four measured tiles.
The voltage estimates cover steady operation, excluding the primer and
the initial power-on event.

The energy extractor uses 40 ns templates. The capture checks every pad
clock transition and removes two quiet 20 ns gaps per cycle for extraction.
The rail replay restores those gaps between current pulses and shifts
data launches with the falling edge. Switching pulse widths are unchanged.
The relevant result is the 400 ns replay in the scan directory. Raw
capture power and the preliminary 200 ns shared-supply report use the
normalization frequency.

The most active five-cycle window after initialization can contain only MAC
activity. The additional `--overlap` screen selects the busiest five-cycle
interval with simultaneous operand, scaler and multiply activity. Compare
both and report the lower voltage. The original and banked implementations
can rank different five-cycle intervals highest.

```sh
for mode in compute write read
do
  export POWER_OUT="$work/$mode" SLOW_MODE="$mode"
  mkdir "$POWER_OUT"
  for f in models profiles drives pads pads-high calibration return-pulses
  do
    ln -s "$work/normal/$f" "$POWER_OUT/$f"
  done
  if [ "$mode" = compute ]
  then
    python3 "$d/capture_serial.py" --cold-check
  fi
  python3 "$d/capture_serial.py"
  if [ "$mode" = compute ]
  then
    python3 "$b/activity.py" q8-step --window meta-fp-mac
    python3 "$d/scan.py" w --overlap
  fi
  if [ "$mode" = read ]
  then
    python3 "$d/scan.py" r --paths
    python3 "$d/scan.py" r --quick
    python3 "$d/scan.py" r --only rlo-Au-2-hot rlo-Cu-2-hot rhi-Cu-1-base
  else
    python3 "$d/scan.py" w --quick
    python3 "$d/scan.py" w --only wlo-Au-0-hot wlo-Au-2-hot whi-Cu-0-base
  fi
done
```

## Capacitor sensitivity and summary

The extra model uses 64-site abutted rows. Vary only those capacitors at
SS/125 °C/3.0 V and FF/−40 °C/3.6 V, keeping all current profiles unchanged.
These stress cases deliberately mix process and temperature assumptions.
They show how the assumed capacitance affects the voltage extremes.

```sh
(
  export SLOW_MODE=normal
  rows="$root/rows"
  POWER_OUT="$rows" python3 "$d/abut_rows.py"
  export POWER_OUT="$root/guard/normal"
  export POWER_BUILD="$PWD/build/asic/shohin-v2-pipeline-guard"
  export POWER_LAYOUT="$POWER_BUILD/fifth"
  python3 "$d/scan.py" rw --baseline --abut "$rows" --quick
  for corner in slow fast
  do
    python3 "$d/scan.py" rw --baseline --abut "$rows" --fill-corner "$corner" \
      --only rlo-Au-0-hot whi-Cu-0-base wlo-Au-2-hot wlo-Cu-2-hot rhi-Cu-1-base
  done
)
(
  export POWER_OUT="$work/normal" SLOW_MODE=normal
  scan_rows() {
    python3 "$d/scan.py" rw --abut "$root/rows" "$@" \
      --only rlo-Au-0-hot whi-Cu-0-base wlo-Au-2-hot wlo-Cu-2-hot rhi-Cu-1-base
  }
  scan_rows
  scan_rows --fill-corner slow
  scan_rows --fill-corner fast
)
python3 "$d/summary.py" "$root/guard" "$work" "$root/tables" --live
```

The [cell comparison](cell-power.csv) separates logic, clock tree and
register power. The scaler register column is a subset of register power.
The total adds the 10% current allowance and excludes SRAM and I/O.
The [rail table](rail-screen.csv) includes local logic and SRAM voltages,
separate die feed peaks and both clock phases. Each endpoint encodes
readback or write stimulus, low or high core source, wire material, SRAM
profile and extracted (`base`) or 1.28× (`hot`) on-die resistance.
For serial compute the write-side fixture drives just the clock.
[Capacitor stress](filler-stress.csv) and
[live readback](read-spice.csv) are separate checks. Each minimum or
maximum is the extreme over that row's cases. The reported low and high
case names refer to local voltage, and may differ from the feed or I/O limits.

## Cross-checks with the detailed pad model

Use Bash and reset to the normal Q8 capture above. Source bias includes the
±0.5% rail tolerance. Run low and high bias with the original SRAM profile
2. Also check profile 0, which produced the highest write overshoot in the
reduced sweep. These are independent 200 ns ngspice simulations. Each deck
includes transistor-level receivers and the routed supply model. Review the
rail maxima as well as the numerical checks in `check.json`. The original
12 ps mixed-filler profile 0 run failed at 92.21 ns with a timestep
underflow. The replay script selects a 10 ps maximum and 0.75 ps
breakpoint spacing for that case. Other writes use 12 ps and 0.5 ps.
All must agree with the independent grid integration within 0.35 mV.
The mixed profile 0 runs with 10 and 6.25 ps maximum steps agreed
within 0.004 mV on both local extremes.

```bash
export POWER_OUT="$work/normal" SLOW_MODE=normal
for fill in control fill4; do
    python3 "$d/write_spice.py" low "$fill"
    python3 "$d/write_spice.py" high "$fill" --base-metal
    python3 "$d/write_spice.py" high "$fill" --base-metal --index 0
done
python3 "$d/write_spice.py" high control --base-metal --index 0 --refine
```

## Tile energy and other current bursts

The nominal tile comparison counts logic and SRAM switching. The five-cycle
comparisons use a 10% allowance on standard cell current. The two measures
cover different time intervals and loads. The single-supply voltage report
that the capture step prints is a separate test of the original fixture.

```bash
for q in q2 q4; do
    python3 "$b/activity.py" "$q"
    python3 "$b/activity.py" "$q" --window b0-read-mac
done
python3 "$b/activity.py" q8-step --window b1-write-mac
extra=(q2_tile256 q2_tile256_b0-read-mac q4_tile256 q4_tile256_b0-read-mac q8-step_b1-write-mac)
for c in "${extra[@]}"; do python3 "$d/windows.py" "$c"; done
```

## Current density

Screen the mixed route with the existing short-high package fixture.
Then recompute injection currents on the six detailed split-source decks
using the original mesh and load hash of each deck. The width checks use the
common grid and physical cuts in the mixed GDS. The model changes capacitor
loading for the split strips. Subcell current and leakage in the replacement
capacitors need a separate assessment.

```bash
e="$PWD/verification/electrical/power"
cases=("${extra[@]}" q8-step q8-step_b1-write-fp)
key=coupled-short-high-routed-2-5ps
for c in "${cases[@]}"; do
    python3 "$b/supply.py" "$c" --scenarios short-high --currents
    python3 "$e/branches.py" "$c" "$key"
    python3 "$e/rows.py" "$c" "$key"
done
python3 "$e/physical.py" "${cases[@]}" --variants "$key"
cp "$POWER_OUT/physical.json" "$POWER_OUT/screen-geometry.json"

c=q8-step_b1-write-fp
variants=()
for fill in control fill4; do
    python3 "$d/write_spice.py" low "$fill" --currents
    python3 "$d/write_spice.py" high "$fill" --base-metal --currents
    python3 "$d/write_spice.py" high "$fill" --base-metal --index 0 --currents
    for bias in low-hot high-base high-base-i0; do
        v="em-banked-$fill-$bias-5ps"
        variants+=("$v")
        python3 "$e/branches.py" "$c" "$v"
        python3 "$e/rows.py" "$c" "$v"
    done
done
python3 "$e/physical.py" "$c" --variants "${variants[@]}"
cp "$POWER_OUT/physical.json" "$POWER_OUT/live-geometry.json"
guard="$PWD/build/asic/shohin-v2-pipeline-guard/power"
python3 "$d/tiles.py" "$guard" "$POWER_OUT" "$work/tables"
```
