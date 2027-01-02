# Return pad transitions

The [manufacturing record](../../../releases/gf180mcu/README.md) lists the
worst transition for the submitted layout. To check another run, use the
[physical shell and a routed build](../../../hardware/targets/gf180-asic/README.md#choose-a-layout)
with the pinned ngspice 47 binary. Use the final GDS from the same build
and the `pad-load/pad-load.json` produced by `make signoff-profile2`. The [load file](../../../hardware/targets/gf180-asic/profile2-fp32/constraints/pad-loads.json)
must match the hash in that report.

From the repository root, set `PROFILE2_BUILD` to the same build used for
signoff. If you selected a different layout, keep `PROFILE2_LAYOUT` set too.

```sh
build=${PROFILE2_BUILD:?Select the signed-off build}
layout=${PROFILE2_LAYOUT:-"$build/candidate"}
mkdir -p build
out=$(mktemp -d "$PWD/build/pads.XXXXXX")
python3 hardware/targets/gf180-asic/profile2-fp32/pad_pex.py \
  --build "$build" --output "$out/pad"
python3 verification/electrical/pads/feasibility.py "$out/pad-sweep" \
  --build "$build" --layout "$layout" --pad "$out/pad" \
  --pdk "${PDK_ROOT:-artifacts/pdk-18519922}/gf180mcuD"
```

`pad_pex.py` extracts one copy of the driven pad from the final
geometry and checks its devices against the reference schematic. `feasibility.py`
checks the GDS, pad extraction, ODB, load file, Liberty and model hashes.
It replays the fastest and slowest routed input ramps for each of the 11
outputs at each process, voltage and temperature point. Where a ramp falls
below the first Liberty point, it also replays that table boundary. The
10–90% measurements use ideal supplies and the retained lumped load for
each pin. See the [channel analysis](../../../hardware/boards/shohin/routing.md)
for receiver timing and the [supply analysis](../power/README.md) for
switching activity. The [package study](../package/README.md) models only
the single-supply fixture.

In `$out/pad-sweep/summary.json`, `strict_pad_sweep_pass` reports the result
from signoff. The separate `all_modes_fail_rise` diagnostic checks the
minimum rise time over every characterized A-to-PAD table entry for every
digital driver mode at the slow corner. Linear interpolation cannot beat
that minimum. A table minimum says nothing about extrapolated operation.
The file also records whether each OCD 24t Liberty block matches its FD
counterpart after the cell library name is normalized. Matching tables
alone do not establish the intended scope of the pad transition rule.

## Interpreting the two limits

The pinned [OCD 24t library](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/pull/12)
sets different transition limits on the two sides of the driver. All 11
Shohin return pads passed across nine corners with the reviewed board loads.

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
