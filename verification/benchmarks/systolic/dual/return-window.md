# Five-cycle return-bus sensitivity

The busiest 32-lane Q2 and Q4 windows include readback. The input-only replay
rejects those transitions. This [optional screen](return_window.py) uses
the original 200 ns captures with a 5 ps step. It estimates the effect of
output switching on the power rails. It cannot qualify output timing or
signal integrity.

## Why the launch time matters

In both Q4 captures the return byte changes from `F2` to `04` in the
fourth cycle. Bits 1, 4, 5, 6 and 7 fall while bit 2 rises. The individual
output drivers have different routed delays. [The results](return-window.csv)
compare timed and deliberately aligned launches on the same core activity.

| Peak I/O supply over Q2 and Q4 | Synchronous | Phased |
|---|---:|---:|
| Per-bit TT early or midpoint, FF early or late | 3.503 V | 3.498 V |
| Common digital VCD edge | 3.650 V | 3.653 V |
| Common FF interval midpoint | 3.676 V | 3.672 V |

The project screens I/O supply at 3.000–3.630 V and core at 3.000–3.600 V.
Across 116 runs the core ranged from 3.052 to 3.483 V on the synchronous
layout and 3.013 to 3.465 V on the phased layout. All feedback solves
converged within 0.22 µV. That measures numerical convergence only.

The largest reduced-model I/O excursion occurs across the rails at site 55
about 138 ns into the window. In the synchronous layout, all six
individual FF arrival intervals include +3.055 to +4.486 ns relative to
the median register edge. The intervals alone cannot establish that all
six paths can switch together at that time. We checked both common
launch patterns directly with transistor models.

## Coupled Q4 check

The [transistor replay](return_feedback.py) puts the 11 return drivers,
their individual loads, the clock, their bond wires, the extracted I/O
ring and the six-terminal core grid in the same 200 ns transient.
The supply and line returns move. Quiet inputs use equivalent pad
capacitance. The core current and output ramps remain prescribed.
The reported peak is local I/O power minus ground, not signal overshoot.

| Timing stress and upstream source | Synchronous | Staggered |
|---|---:|---:|
| Common VCD ramp start, 3.38680 V | 3.60553 V | 3.60996 V |
| Common FF midpoint, 3.38680 V | 3.63883 V | 3.63800 V |
| Common FF midpoint, 3.36675 V | 3.61689 V | 3.61611 V |

VCD uses SRAM index 0 and a 10 ps maximum step. The FF overlap uses
index 2 and 12 ps. The synchronous 6 ps repeat reached 3.63888 V,
within 0.05 mV of the 12 ps result. Its I/O rail exceeded 3.630 V for
about 0.30 ns at the wider source tolerance. Reducing only the high
endpoint by 20.05 mV and rescaling core charge brought the peak below
3.630 V in both designs. The lower endpoint stays essentially unchanged.
The tighter synchronous run uses 6 ps and the staggered run 12 ps.

The stress deliberately aligns several bits whose timing ranges overlap.
Actual launch correlation and board parasitics remain unknown. The
tighter source is a design target, with only 13 mV of simulated upper
margin. Check the regulator over line, load and temperature, switch
behavior and the actual return paths before relying on it.

## Reduced model

- Each data bit uses its own `out0` through `out7` FF pad extraction,
  `Vshape`, bond, routed load, receiver and 10 kΩ pulldown. VALID uses
  `out9` with the same-cell READY ramp. READY and all 32 inputs stay low.
  IRQ stays high with a static 10 kΩ equivalent load.
- The [board fixture](../paired/power/envelope.md) pairs 3.33320 V with the long gold
  wires and 3.38680 V with the center copper profile. Each output pulse
  is measured separately on fixed rails, with the line return at ideal
  ground. The replay includes signal-to-supply mutual inductance and the
  clock input's voltage feedback. It omits rail feedback into the output
  drivers, moving line returns and coupling between signal wires.
- `vcd` starts all ramps at the captured pad transitions (+2 ns).
  `early` and `mid` place each ramp's half-height at the early or midpoint
  TT pad-input driver arrival. `ff-early` and `ff-late` use the analogous
  fast library bounds. `ff-common` aligns half-height crossings within
  each transition's intersection of FF arrival intervals. These change
  only the output timing. The nominal-RC core replay remains the same.

## Reproduction

Run after the [powered tile captures](README.md) for Q2 and Q4, using
each layout's own `POWER_BUILD`, `POWER_LAYOUT` and `POWER_OUT`.
Use the same `PYTHONPATH` as in [power.sh](power.sh).

```sh
python3 "$dual/return_window.py" --prepare
python3 "$dual/return_window.py" --indices 0 1 2 3
python3 "$dual/return_window.py" --indices 0 2 --launch early mid ff-early ff-late ff-common
python3 "$dual/return_window.py" --cases q4_tile256 --indices 1 3 --launch ff-common --scenarios short-high
```

Each CSV row aggregates the indicated launch and workload across both
source endpoints and the SRAM indices tested. The three peak columns
identify the largest I/O voltage. Each individual run is in
`$POWER_OUT/<case>/coupled-<scenario>-return-<launch>-<index>-5ps/rail.json`.


The coupled check also uses the high-source deck from the feedback
stage. Each run verifies the chosen layout, activity, the actual clock
connection, initial capacitor state and current balance. The FF crossings
are specific to the two recorded layout hashes.

```sh
python3 "$dual/return_feedback.py" high --step 10
python3 "$dual/return_feedback.py" high --common --step 12
if [ "$mode" = sync ]; then
    python3 "$dual/return_feedback.py" high --common --step 6
    python3 "$dual/return_feedback.py" high --common --step 6 --trim
else
    python3 "$dual/return_feedback.py" high --common --step 12 --trim
fi
```
