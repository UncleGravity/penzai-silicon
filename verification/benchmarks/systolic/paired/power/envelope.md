# A supply target for the next board

For the 32-lane board target, use the [return-bus results](../../dual/return-window.md).
The lower high-side limit in that study accounts for simultaneous output switching.

The initial cross-design comparison uses **3.36 V ±0.5% plus a separate ±10 mV
source disturbance**. Apply the 3.33320 and 3.38680 V endpoints at the
averaged buck source, ahead of the inductor. Keep the protection switch.
Reserve a low-inductance capacitor site on its output with a short ground
return. Recheck the actual converter, switch, feedback divider, layout and
effective capacitance before selecting parts.

The [16-lane screen](envelope.csv) replays eight [nonlinear captures](nonlinear.md)
against two bond profiles, two supply endpoints, two regulator setpoints
and six feed networks. Each observation spans five clocks at 25 MHz.
These are estimates from captured currents. They do not qualify a new
package, PCB or chip.

| 3.36 V, 1 nH loop and 47 nF output bypass | Core min–max | SRAM min | I/O min–max | Switch output min–max |
|---|---:|---:|---:|---:|
| Routed launches | 3.044–3.486 | 3.067 | 3.280–3.428 | 3.311–3.413 |
| All data launched together | 3.042–3.486 | 3.067 | 3.159–3.568 | 3.284–3.455 |

All values are volts. Both rows include the long 20 µm gold and center
25 µm copper wire models. Alignment removes roughly 140 mV of upper I/O
margin but moves the core floor by only 2 mV. A 3.35 V setpoint exchanges
about 9 mV of core headroom for 10 mV of I/O headroom. With a wider engine,
check both edges of the source range again.

## What the board changes buy

The upstream circuit retains the 50 mΩ / 320 nH coil, extracted planes
and 8 µF effective pre-switch bypass. At 3.36 V the original 45 mΩ / 3 nH
switch path peaks at 3.494 V. Shortening its loop to 1 nH lowers that peak
by 9 mV. Adding 47 nF effective at the output (20 mΩ, 0.5 nH to C201
ground) saves 36 mV on its own and 40 mV with both changes. Combined,
they improve the internal floor by **less than 1 mV**. Most of the core
margin comes from setting the voltage.

The switch model permits instantaneous reverse current. The extra bypass
alone held the reverse peak to 2.6 mA, versus 10.7 mA with both changes.
Check the switch's behavior before spending layout effort on the last
4 mV. The switch input, output and regulator feedback are distinct from
the [overvoltage divider](../../../../../hardware/boards/bringup.md).
The 3.455 V output excursion alone cannot establish a trip.

The table uses `short-bypass`. The CSV also includes `existing`,
`short-loop`, `post-cap`, and two illustrative combinations. The weak
case uses 45 mΩ / 1.5 nH and 33 nF at 25 mΩ / 0.75 nH. The strong case
uses 30 mΩ / 0.5 nH and 68 nF at 10 mΩ / 0.3 nH. These sample component
variation without claiming worst-case coverage.

## Method and checks

The replay reconstructs the routed power grid and checks activity,
stimulus, terminal currents and waveform hashes. It recovers board
voltages from measured supply and signal-return currents, then solves
for the change in supply-wire currents, board voltages and local rails.
The model retains mutual inductance with the data, clock and active READY
wire, all 30,781 core probes and 72 I/O ring locations. Core and SRAM
charge scale with source voltage. Quiet high outputs include the
captured pulls or an additional 3.63 V / 9.9 kΩ each.

The saved signal currents and input pad voltages stay fixed. Moving
from gold to copper also changes geometry. The I/O response to the
supply change uses passive capacitances. Swapping the package under
an aligned capture is particularly sensitive to those approximations.
Use fresh transistor transients to test the selected combinations.

* Predicting the saved 3.320 V case from 3.285 V and vice versa reproduced
  core, I/O and switch output extrema within 0.056, 0.508 and 0.068 mV.
  This checks a supply shift with unchanged wiring.
* Reducing the integration step from 5 to 2.5 ps for 24 selected cases
  moved core extrema by at most 0.083 mV and I/O extrema by 0.94 mV.
  At 1.25 ps the aligned copper case still gave a 3.0415 V floor and
  3.5687 V I/O peak. Its estimated input overshoot changed from 148 to
  157 mV. Treat these pad excursions as a screen. The CSV reports
  magnitudes above local VDD and below local ground.

## Reproduce

From the repository root in the [power environment](nonlinear.md#reproduce),
set `POWER_BUILD` to the absolute local `build/asic/shohin-v2` path,
`POWER_LAYOUT` to `$POWER_BUILD/candidate` and `POWER_OUT` to fresh scratch.
Follow the model unpack, receiver loads and two activity commands there.
The coupled archives stay local. Extract them separately from the new
calibration.

```sh
replay="$POWER_OUT/replay"
mkdir -p "$replay"
for n in low raised upper measured tracked write-lowm625 write-upper12 aligned12
do
    tar -xzf "$POWER_BUILD/qualification/power/coupled/$n.tar.gz" -C "$replay"
    python3 "$power/envelope.py" "$replay/calibration/runs/$n" > "$replay/$n.csv"
done
python3 "$power/envelope.py" --summary "$replay" > "$replay/envelope.csv"
```

Use `--step 2.5` on `low`, `write-upper12` and `aligned12` for the
3.36 V short-bypass and weak cases or `--step 1.25` on `aligned12` for
short-bypass alone. Write finer results to separate files.
For a fresh coupled deck, use `nonlinear.py` with `--fixture short-low`
or `--fixture short-high` and `--tracked`. Add `--prepare` to inspect
it first. The low fixture uses gold and slow launch, the high fixture
uses copper and fast launch. Use `--aligned` for the artificial launch.
