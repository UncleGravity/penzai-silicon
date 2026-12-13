# Return-window replay

**One SRAM read per clock keeps this Q8 readback above 3.0 V.** At the
lower split supply, the minimum moves from 2.956 V on `fast2` to
3.035 V on `fast`, a 79 mV improvement. The reduced model agrees
with those two minima within 2 mV. The dedicated snapshot clock gate
on `guard` keeps this window above 3.0 V with 25 mV left. Its reduced
model overestimates both SPICE minima by about 10 mV.

All three powered traces return `00 00 ff 00 00` with the same host inputs.
Each test selects the busiest matching window in its own routed design.
The clock numbers and internal activity can differ.

| Schedule | First clock | Banks read on five successive clocks | Lower supply result |
| --- | ---: | --- | --- |
| [fast2](return.csv) | 356 | 0+2, 0, 1, 0, 0 | Logic reaches 2.956 V on the first read, about 80 ns before the data changes. The grid spends 1.30 ns below 3.0 V. |
| [fast](one-return.csv) | 620 | 2, 0, 1, 2, 0 | The minimum occurs at SRAM on the fourth read. Logic stays above 3.039 V. |
| [guard](guard-return.csv) | 620 | 2, 0, 1, 2, 0 | Logic reaches 3.025 V after the fifth falling edge. SRAM stays above 3.036 V. |

**Receiver undershoot still needs review.** All six SPICE transients
pass the initial bias and current checks. The receivers reach the expected
levels and cross 0.8, 1.5 and 2.0 V once per transition. Bits 4, 5 and 6
dip below −0.3 V. Bit 7 does too for 79 ps on the upper `fast` case
and 74 ps on the upper `guard` case.
Bit 5 has both extrema and the longest excursion in every run. Check
the chosen receiver, clamp current and actual board routing before
signing off signal integrity.

| Schedule | Split source | Core range | I/O rail range | Receiver range | Bit 5 below −0.3 V |
| --- | --- | --- | --- | --- | --- |
| fast2 | Lower, gold | 2.956–3.488 V | 3.091–3.348 V | −0.362–3.497 V | 0.451 ns |
| fast2 | Upper, copper | 3.007–3.560 V | 3.128–3.419 V | −0.379–3.533 V | 0.463 ns |
| fast | Lower, gold | 3.035–3.493 V | 3.096–3.348 V | −0.356–3.496 V | 0.437 ns |
| fast | Upper, copper | 3.083–3.559 V | 3.136–3.409 V | −0.369–3.533 V | 0.442 ns |
| guard | Lower, gold | 3.025–3.485 V | 3.090–3.347 V | −0.353–3.491 V | 0.407 ns |
| guard | Upper, copper | 3.055–3.554 V | 3.127–3.416 V | −0.364–3.530 V | 0.422 ns |

The table uses SRAM profile 0 and the extracted fast data paths.
The CSVs include all four Q8 profiles, two launch schedules and the
SPICE runs. Time starts at each five-clock window. Receiver fields
are blank for reduced runs. Voltages use the board reference at each
receiver. `review.json` reports time below −0.3 V per pin using linear
interpolation. The separate reduced Q4 test on `fast2` has one read
at a time and stays above 3.060 V.

See the [68 Ω comparison](damping.md) for the planned board revision.

## Reproduce the test

Use the [pipeline power setup](../dual/power.sh) and a fresh power
directory per layout. Start from its `q8-step` and `q8-step_b1-write-mac`
captures. Include the main Q4 capture for `fast2`. Set `schedule` to
`fast`, `guard` or `fast2` in Bash. Existing `low` and `high` write fixtures
can be reused. Otherwise prepare them without simulating the writes.

```bash
b=verification/benchmarks/systolic/paired/power
d=verification/benchmarks/systolic/dual
case "$schedule" in
    fast|guard) python3 "$b/activity.py" q8-readback ;;
    fast2) python3 "$b/activity.py" q8-readback --dual-reads ;;
    *) exit 2 ;;
esac
python3 "$d/return_window.py" --prepare --split
python3 "$d/return_window.py" --split --indices 0 1 2 3 \
    --cases q8-readback --launch ff-data ff-grouped
if [[ $schedule = fast2 ]]; then
    python3 "$b/activity.py" q4 --dual-reads --window return
    python3 "$d/return_window.py" --split --indices 0 2 \
        --cases q4_tile256_return --launch ff-data ff-grouped
fi
runs="$POWER_OUT/calibration/runs"
[[ -f "$runs/low/deck.cir" ]] || python3 "$b/nonlinear.py" low --prepare \
    --case q8-step --fixture short-low --step 8
[[ -f "$runs/high/deck.cir" ]] || python3 "$b/nonlinear.py" high --prepare \
    --case q8-step_b1-write-mac --fixture short-high --step 12 --aligned
python3 "$d/return_feedback.py" low --case q8-readback --step 12 \
    --launch ff-data --index 0 --split --low
python3 "$d/return_feedback.py" high --case q8-readback --step 10 \
    --launch ff-data --index 0 --split
```

The write fixtures supply the routed clock and board model. The return
tests replace the data activity, all output drivers and the core load.
The split-source runs use 10 pS for both shunt and minimum conductance,
even when a write fixture needed 100 pS to find its initial bias.
Each run solves and checks its own DC state.

Q4 selects an isolated response with the most transitions on the fourth
edge, breaking ties by falling bits and then the later window. Q8 reads an
inactive bank during compute and checks the `00 00 ff 00 00` response.
The Q8 host keeps the final request CRC on the data inputs. Q4 keeps
those inputs at zero. In the electrical tests those quiet inputs have
the extracted capacitance of an idle pad. Their individual transistors
and cable terminations are outside this model.

## Which launches matter?

`ff-data` requires inactive reset and matches every output transition to
its source register in the powered trace. OpenROAD measures rising and
falling paths from each register to its pad input at the fast corner.
`return-paths.json` records the minimum and maximum arrival and ramp at
all three RC corners relative to the median register edge. The replay
uses the earliest paths at minimum RC.

Four delay cells on bits 0, 4, 5 and 6 separate those edges from bits
1, 2, 3 and 7. The `ff-grouped` sensitivity pushes the direct bits late
and the delayed bits early, aligning each group within its measured
intervals where possible. Those timing extremes may not occur together.
The older `ff-common` screen and `--common` transient align the whole
byte using driver arrival ranges that also include the reset path.
Treat that as a diagnostic. It can erase the intentional staggering
even when the reset signal in the trace never changes.

The delayed group's earliest transition follows the direct group's
latest transition across all three RC corners at fast PVT. Minimum
gaps (rising/falling, rounded down) are 974/892 ps on `fast2`, 896/880 ps
on `fast` and 933/931 ps on `guard`.

## What changes with the board?

The independent sources in `--split` are 3.44 V core and 3.30 V I/O,
each ±0.5% before the coil. Each has its own passive feed and switch.
The socket, CoB, grounds and return loads are shared. To test the
shared 3.36675 V source, select `--trim --scenarios short-high` on
the prepare and reduced commands, then `--trim` on the high feedback
command. Drop `--split` throughout and skip the low feedback command.

Use the low source with `--low` for the high-resistance gold-wire case.
The high source models the center copper-wire case. The index selects the
captured SRAM current profile and timing bound. In particular, 0 and 2 are
the early edges of two different SRAM models. Check both for the first
simultaneous read, which can precede the byte transitions.

The reduced screen drives the recorded positions with independent
fixed-rail current pulses, using the archived per-pad ramps. The detailed
transient applies the extracted minimum data ramps to all
eight drivers for both registered modes, then solves all 11 outputs and
the clock together with the board, package and distributed core grid.
Check the core and I/O ranges separately, including every receiver's
settled levels and its threshold crossings in `review.json`. These are
source and timing sensitivities for a future board.
