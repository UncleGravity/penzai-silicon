# Replaying the supply tests

Use the [Guard layout and power setup](../pipeline/power.md). Start with
the authenticated model archives, the `guard/fifth` build and a fresh
`POWER_OUT`. Keep the pins, 16 KiB SRAM, routes and board assumptions
fixed. The grant experiment changes only the issue of host writes in
simulation. Its power estimates exclude the new control gates and wires.

## Checks on the recorded activity

The [testbench probe](grant_tb.sv) drives the write-request term on
one specific powered netlist. The capture script checks its SHA-256
before use. A pass-through probe must reproduce the full unmodified
trace including every transition at every timestamp. The comparison
ignores the file date and the order of changes within a timestamp.

The Q8 stress job overlaps a 4 KiB write to the other weight bank with
computation. The test checks the tile result and all 1,024 written words.
For serial execution the engine must finish before the transfer drains.
The clock gates remain under the control of the simulated design.

Use Bash from the repository root in the physical development shell.
Keep the environment from the Guard run. `POWER_BUILD` must point to
the build root, `POWER_LAYOUT` to its `fifth` directory and `POWER_OUT`
to the directory with the Guard captures. The original `trim-min` and
`trim-max` tests are the detailed controls.

```bash
set -eu
s=verification/benchmarks/systolic/schedule
export PYTHONPATH="$PWD/$s/../pipeline:$PWD/$s/../dual:$PYTHONPATH"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
work=$(mktemp -d)
for mode in control serial quiet meta early; do
    python3 "$s/capture_schedule.py" "$mode"
done

window() {
    python3 "$s/window.py" "$1" "$2" --out "$work/screens"
}
for mode in guard serial meta quiet early; do
    window "$mode" peak
    window "$mode" meta-fp-mac
    if [[ $mode != guard ]]; then window "$mode" fixed; fi
    if [[ $mode != serial ]]; then window "$mode" b1-write-fp; fi
    if [[ $mode == guard || $mode == meta || $mode == quiet ]]; then
        window "$mode" b1-write-snapshot
    fi
done
python3 "$s/window.py" guard b1-write-fp --idle-writes --out "$work/idle"
for shift in 0 -250 -350; do
    python3 "$s/window.py" guard b1-write-fp --grid --shift-ps "$shift" --out "$work/grid$shift"
done
```

`fixed` starts at clock 534 of each trace. A stall changes which operations
occupy those clocks. `peak` selects maximum logic switching.
The other windows independently maximize overlap
over five consecutive clocks, breaking ties by switching activity.
`meta-fp-mac` means that metadata, scaling and the first compute row all
run. `b1-write-fp` and `b1-write-snapshot` use actual bank 1 write commands
at the SRAM clock, paired with scaler and handoff clocks respectively.
An absent overlap is excluded. These are selected bursts, not an
exhaustive search over inputs or time.

The idle-current test substitutes the idle waveform for the four writes
in the original window. It checks the original waveforms against the
recorded bank commands before substitution. The [quiet bus](quiet-bus.md)
test instead freezes the 32 input drivers. Both isolate one effect with
the rest of the activity fixed. Neither is a valid payload transfer.

## Voltage feedback

The reduced replay uses per-cycle switching and the split source fixture
with 3.446 V core and 3.3 V I/O, each with a total ±0.5% allowance.
The four sample combinations per window use both bond materials.
The 64-case grid crosses both sources, wires, launch choices and four
combinations of SRAM profile and clock bound. The detailed ngspice write tests use copper,
aligned launch, early SRAM profile 2 and 3.3165 V I/O. Each requires a
valid DC bias and independent grid replay within 0.35 mV. Compare
voltage extrema against the separate 3.030–3.600 V design goal.

```bash
for test in deferred-min early-min handoff-min fp350-min fp350-max; do
    python3 "$s/schedule_spice.py" "$test"
done
python3 "$s/fp_stagger.py" q8-step_peak --extra --out "$work/peak-fp"
# Use the low write fixture and readback capture from the pipeline setup.
python3 "$s/return_spice.py" 0
python3 "$s/return_spice.py" -350
python3 "$s/return_spice.py" -350 --tight
python3 "$s/schedule_results.py" "$work"
```

The first three runs test the low source during the metadata windows
of Quiet and Early, then the snapshot window of Quiet. The two metadata
windows hold the input bus at all ones and all zeros respectively. The two `fp350` runs use the original write burst at both
source limits with the scaler clock and register loads moved earlier.
The write tests use a 12 ps maximum step and 0.5 ps minimum
breakpoint interval except for `early-min`. Its original solve stopped
at 33.866 ns with a timestep underflow. The retry uses 6.25 ps and
0.75 ps, preserving the same loads, bias and acceptance checks.
Append `--report` to the write simulator command to verify an existing run.

Readback uses the recorded clock-620 Q8 activity, SRAM profile 0, fast
data launches, gold wires, 3.2835 V I/O and the original 47 Ω branches.
The three 12 ps transients use the low supply only. The third assumes
a tighter ±0.25% core supply with no change to the I/O source. These
checks include the DC bias, current balance, receiver levels and
threshold crossings. The independent 0.35 mV replay test applies only
to the writes. Use `--review` to recheck completed readback runs.
See [clock timing and readback](fp-stagger.md) for the other checks.
