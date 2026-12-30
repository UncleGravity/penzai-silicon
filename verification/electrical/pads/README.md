# Return pad transitions

The [release](../../../releases/gf180mcu/README.md) records the P4 results. To rerun the sweep, use a [routed ASIC build](../../../hardware/targets/gf180-asic/README.md#choose-a-layout), the pinned stock ngspice binary, the final GDS and `pad-load/pad-load.json` from `make signoff-profile2`. New reports use the
[reviewed external loads](../../../hardware/targets/gf180-asic/profile2-fp32/constraints/pad-loads.json).
An archived report needs the exact load file named by that report. In the pinned ASIC shell, set
`BUILD` to the build directory and `OUT` to a new results directory. Use
`LAYOUT` for the chosen `candidate` or `eco-final` directory.

```sh
python3 hardware/targets/gf180-asic/profile2-fp32/pad_pex.py \
  --build "$BUILD" --output "$OUT/pad"
python3 verification/electrical/pads/feasibility.py "$OUT/pad-sweep" \
  --build "$BUILD" --layout "$LAYOUT" --pad "$OUT/pad"
```

The first command extracts one copy of the driven pad from the final
geometry and checks its devices against the reference schematic. The second
checks the GDS, pad extraction, ODB, load file, Liberty and model hashes.
It replays the fastest and slowest routed input ramps for each of the 11
outputs at each process, voltage and temperature point. Where a ramp falls
below the first Liberty point, it also replays that table boundary. The
10–90% measurements use ideal supplies and the retained lumped load for
each pin. Use the [package study](../package/README.md) for simultaneous
switching and the [channel analysis](../../../hardware/boards/shohin/routing.md)
for receiver timing.

In `pad-sweep/summary.json`, `strict_pad_sweep_pass` preserves the original
electrical result. The separate `all_modes_fail_rise` diagnostic checks the
minimum rise time over every characterized A-to-PAD table entry for every
digital driver mode at the slow corner. Linear interpolation cannot beat
that minimum. A table minimum says nothing about extrapolated operation.
The file also records whether each OCD 24t Liberty block matches its FD
counterpart after the cell library name is normalized. Matching tables
alone do not establish the intended scope of the pad transition rule.

## Interpreting the two limits

The pinned [OCD 24t library](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/pull/12)
sets different transition limits on the two sides of the driver. All 11
P4 return pads passed across nine corners with the reviewed board loads.

| Pin on `gf180mcu_ocd_io__bi_24t` | Library limit | Worst modeled transition |
| --- | ---: | ---: |
| Internal data input `A` | 1 ns | 0.199 ns |
| External output `PAD` | 5 ns | 4.979 ns |

The tightest case was a rising edge on `c2h_data[7]` at the slow corner,
leaving **21 ps of transition margin**. Measure the return edges on the
assembled carrier. This margin is separate from setup and hold slack.

`signoff.py` checks the eleven routed return connections and reads the
PAD limit from OpenSTA. Only the PAD and port on those nets use 5 ns.
The design-wide 1.5 ns target and tighter cell limits remain in force
elsewhere, including the 1 ns limit on the driver's internal controls.

Each corner retains the unfiltered `checks.rpt` and the library-only
`checks-libonly.rpt`. A return can appear twice in the first report,
once at the PAD and once at its port. `external_rows_above_core_target`
counts those rows. The strict result also requires the loaded sweep to
pass. The transistor replay is a cross-check. A failed or truncated
transient supplies no waveform measurement.
