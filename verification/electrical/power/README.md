# Supply and interconnect checks

For the selected layout, begin with [Lean power qualification](lean.md). It defines the four write cases, held D31 levels, solver settings and pass criteria for the 47 Ω motherboard. The [archived staggered study](../../../releases/profile2-rev3-power-2026-12-08/README.md) used different calibration.

## Standard screen

Run from the checkout root in the physical Nix shell with the pinned GF180 libraries. The screen requires a routed build, nominal SPEF, filled GDS and the model archives below. It captures switching activity and checks local voltages and current density. Run the additional two-way checks in the Lean procedure to include voltage feedback from the package.

```sh
export POWER_BUILD=build/asic/profile2-lean-dec9
export POWER_OUT=build/verification/electrical/power/review-lean
sh verification/electrical/power/run.sh
```

`make electrical-power PROFILE2_BUILD="$POWER_BUILD"` is equivalent. The shell
prefers `candidate` over `eco-final`. Use `POWER_LAYOUT` to select an explicit
layout within that build. Set `POWER_OUT` to a fresh path for each physical
revision. Its default is `build/verification/electrical/power/<build name>`.
A full run stops if the capture directory already exists. Resume by running
individual stages, in order, with the same environment and unchanged inputs.

| Stage | Evidence |
| --- | --- |
| `prepare` | Analytical RC and coupled-inductor tests, checked local models, ngspice pin-current templates |
| `capture` | Powered gate simulation, SRAM transactions, TT clock arrivals, extracted VDD and VSS grids, six-wire control, startup after warm reset |
| `simulate` | Five-cycle coupled transients, quiet-I/O controls and wire, phase and step-size sensitivities |
| `em` | Branch and M1 row current, aggregate cell demand, physical pad matches and winning M1 cross sections |
| `report` | Machine-readable `summary.json` and assertions against the selected layout |

For example, `sh verification/electrical/power/run.sh report` rechecks the
saved outputs. Python assertions must be enabled. The default input folder
`artifacts/releases/lean-dec9/inputs` contains `verified-models.tar.gz`,
`power-drives.tar.gz` and `power-profiles.tar.gz`. Override it with
`POWER_INPUTS`. Each relevant extracted file is checked against the package
manifest, `drives.json` or `profiles.json`. The manifests preserve original
sources for provenance. The current run does not need the historical
experiment folders. The board matrix and pad positions are design-specific.
Changes to these inputs require new extraction.

## What the regular check measures

The powered cocotb test compares computed values, transferred data and CRCs.
Q8 and Q1 run while the host writes the other bank. The selected five-cycle
window maximizes a scalar switching proxy in the entire recorded transfer.
The additional Q1 window at cycle 429 includes internal SRAM reads and writes
and READY transitions. Q8 flip alternates AA and 55 bytes, so all pins switch
in opposite groups. Q8 step alternates 32-bit zero and all ones to switch
all pins in one direction. The warm-reset check uses the six-wire core model
and verifies a new job after four reset and four release clocks.

The 25 MHz model has a 23 ns high phase. The replay starts 8 ns after the
raw window boundary, 10 ns before the first pad rise. This preserves five
complete clock pulses. The report checks the window offset, the rising and falling
gate enables and the SRAM commands against the saved VCD. Use the same window alignment for all comparisons.

The model uses measured gate activity
with estimated TT logic, register and clock current plus a 10% allowance,
placed capacitance in 16 by 12 zones, metal resistance scaled by 1.28 and
two measured FF85 SRAM current shapes at early and late routed skews.
The coupled model applies 3.294495 V at U12 pin 6 relative to U11 pin 8.
This point is downstream of the switch and upstream of the socket. Assumptions
include 85 °C copper, 90 mΩ and 0.6 nH per socket contact and 47 nF per
modeled bypass with series parasitics. The primary wire profile assumes
20 µm wire, 0.40 mm die height and a 0.70 mm apex. The alternate profile
uses 25 µm, 0.25 mm and 0.45 mm. The package is an engineering estimate.

The backward-Euler solver preserves the actual six core and ten I/O supply
wires, board networks, distributed I/O ring and mutual terms from the
switching pins. Each input uses the D31 extracted pad with a representative
27.2 fF output load. CLK uses a 25.1 fF template. The READY output has its
own channel. Templates are FF at −40 °C and a fixed supply. Captured data
transitions are applied 4 ns before the delayed fall. A separate sweep moves
them to 4 ns after the fall. This sensitivity does not certify protocol timing.
The mean core current is measured through the reduced grid ports. Output
`extrema.npz` records each SRAM’s lowest and highest paired local supply
(columns 0–15, in bank then byte order) and logic (column 16) at each step.
The VCD event list starts at the first selected register rise. Its current
trace starts 10 ns earlier. Register rises therefore occur at 10 + 40j ns.
Add the bank skew for SRAM and subtract the median clock insertion delay
for the clock pad. Apply each FPGA data offset relative to the falling pad
clock. READY uses its captured register-relative time. The report checks
`first_register_rise_ns` to reject evidence made with the old origin.

The report checks paired local VDD minus VSS against 3.000–3.600 V in the
core and 3.000–3.630 V in the I/O domain on primary captures, compares the original six-wire solver within 1 µV and checks
the 5 ps to 10 ps change within 1 mV on the two write controls. Review all
sensitivity values separately. The fixed 0.300 Ω per supply wire and extra
20 mV steady loss are hypotheses. Source bounds and the 3.442 V sensitivity
translate fixed-current waveforms to the modeled source point. They omit
bias-dependent changes in current and an extra measurement allowance.
Gate-level activity omits some glitches and
device-level variation. Only the selected 200 ns intervals are screened.
The primary write cases begin with fully charged capacitors and zero inductor
current. A separate sensitivity initializes every energy-storage element from
the periodic solution of a repeated current trace. It repeats five cycles of
standard Q8 or the first two cycles of Q8 step, preserving alternating edge
direction. This estimates the effect of sustained prior demand. The preceding
activity is synthetic.

## Upper supply sensitivity

Run `sh verification/electrical/power/run.sh upper` after `simulate`.
The Q8 step repeats at the 3.442 V source with all four input current
templates regenerated at that bias, for both wire profiles. The additional
center-profile controls use a periodic initial state, a 10 ps step and,
separately, the ratio 3.442/3.300 applied to the aggregate core and SRAM
current. The ratio tests a first-order switched-charge assumption at the
higher voltage on top of the existing activity allowance. It does not
recharacterize the transistors, pulse widths or propagation times. Inspect
`q8-step/upper*/summary.json` separately for the 3.600 V core and 3.630 V
I/O thresholds and excursion times. This optional stage records numerical
results independently of the primary low-source exit status.
The 2.5 ps and 1.25 ps checks refine integration of the network with
linear interpolation between the original 5 ps core-current samples.
They preserve integrated charge. They cannot restore missing gate glitches.

To replace aligned launches with the routed FPGA clock and data timing,
run `python3 verification/electrical/power/launch.py "$BRIDGE_ROUTE"`
after `upper`. Use the Vivado bridge route directory containing `routed.dcp`,
`datasheet.rpt`, the clock reports and `sampler-timing.tsv`. For each of
four slow/fast min/max cases, this step applies 32 individual pin offsets
to the center wire profile at both supply limits with a 2.5 ps step.
It also repeats the higher-bias case with the extra current allowance.
All pins reuse the D31
current template. Board flight-time differences are excluded.

## Return-byte check

First obtain a matching `routed` 30-wire package replay with IRQ and VALID
high, READY low, D31 at the corresponding level and the same DEF and minimum
SPEF. Run the two sampled directions separately.

```sh
a=verification/electrical/power
sh "$a/run.sh" readback "$LOW_D31_DECK" q8-readback
sh "$a/run.sh" readback "$HIGH_D31_DECK" q8-readback-high
```

These cases keep the same Q8 operands. Inactive-bank reads of 1032 and
1024 bytes leave request CRCs `0x53865ab9` and `0xa5c2395f` on the host
pins. The test checks the held CRC, compute progress, payload and final
result. It selects the most active complete window with return bytes
00, 00, FF, 00, 00. The VCD check rejects an incorrect bit on any monitored
input, clock or handshake pin. The analog model measures D31, CLK, RESET,
all eleven return outputs and all sixteen supply bonds. The other 31
host-data levels are represented by quiet pad loads.

`readback.py` checks the 70 mA lumped-core calibration within 1 mV, removes
that load and its capacitor by KCL, and applies the extracted I/O bond
currents, residual core-side pad loads and mutual induction to the distributed
compute model. The first analog pad midpoint is aligned to the third routed
clock rise. Only the overlapping 61 ns are reported. The ring and D31 fields
are from the nonlinear SPICE run. Logic and SRAM are from the coupled
replay. A separate estimate reports the change in I/O feed voltages if
all measured I/O currents stay fixed. The two-way check below solves the
package and grid together. Supply excursions and durations are reported in
`<case>/<deck>/summary.json`. The readback command validates the simulation
and records excursions for engineering review. Its exit code is not a
voltage qualification.
The report preserves the simulator hash and marks any run outside the
reviewed stock ngspice build as diagnostic. Check this field before quoting
results from the sidewall-charge sensitivity.

For a separate nonlinear feedback sensitivity after the readback check, run
`python3 "$a/pulse.py" "$LOW_D31_DECK" --case q8-readback --index 0`.
The command changes only one source in the original 30-wire SPICE deck.
It replaces 70 mA with the total time-varying logic and SRAM current from
the matched routed capture. Breakpoint interpolation must stay within 50 µA
and 0.1% of integrated charge. The deck retains its original lumped core
capacitor, fixed launch offsets and DC starting point. Use the two-way check
below to include the distributed grid and prior core activity together.

### Two-way readback check

Use the same `POWER_BUILD` and `POWER_OUT` as the readback captures above.
Run this separately from `make electrical-power`. It solves the nonlinear
package and the distributed grid in the same ngspice transient. For example,
set `IO` to the directory containing the completed routed package runs and
choose a fresh destination for each simulation.

```sh
a=verification/electrical/power
out="$POWER_OUT/feedback"
python3 "$a/feedback.py" "$IO/routed-low-d311" "$out/low"
python3 "$a/feedback.py" "$IO/routed-high-d311" "$out/high"
python3 "$a/feedback.py" "$IO/routed-high-d310" "$out/cold" --cold --step 8
python3 "$a/feedback_replay.py" "$out/low" "$out/high" "$out/cold"
```

The script verifies the layout, powered trace, package inputs and stock
ngspice 47 binary. The source deck selects the supply and held D31 level.
Use `--index 0` through `--index 3` for the two SRAM profiles with early
and late clock arrivals. The default maximum step is 12 ps. The 0.75 ps
minimum breakpoint spacing helps with closely spaced solver events and
leaves the requested waveforms unchanged. Use `--minbreak 0` for the
simulator default or `--sparse` for a different linear solver. Reject aborted
and incomplete traces even when ngspice exits successfully.

The six core bonds land at distinct feeds. The signed conductance matrices,
placed capacitances and per-port load traces replace the lumped capacitor
and current source. The core-side pad pins sense the mean of three feeds per
rail. Each feed carries a third of the pad current. This approximates the
pad connections. The pad transistors respond to the evolving supplies.
Logic and SRAM demand follow the recorded activity with fixed current
profiles and launch times.

By default the inputs hold their starting levels during the preceding
core activity. Use `--cold` to start at the DC operating point of the first
sample of the 61 ns bus window. Both runs use the original deck's clock
anchor. Only the 61 ns window is scored.

* `summary.json` checks bus behavior and the I/O ring. Its `core_V` is the
  voltage across the mean feeds.
* `feedback.json` checks local VDD minus local VSS at paired logic and SRAM
  probes. Inspect `passes_voltage_screen`, `bus_logic` and
  `passes_current_check`. The last flag is a numerical check. An internal
  current mismatch of 1 µA or more marks a diagnostic run. The script
  retains the report and exits with an error for any failed check.
* `extrema.npz` stores local voltage envelopes at the solver's time points.
  The optional replay uses the measured pad and bond currents and the
  original load samples in a separate backward-Euler solver. Compare the
  extrema and pointwise feed differences in `replay-1.25/check.json`.
  The 1.25 ps step applies only to this independent integration.

The [Lean readback procedure](lean.md#reproduce-the-checks) specifies the paired time steps for each high-source run.

### Supply window from one-way controls

After `upper` and both D31-low readback runs, compare matching solver,
geometry and bit patterns at the two supply limits with
`python3 "$a/source_window.py" "$LOW_SOURCE_DECK" "$HIGH_SOURCE_DECK"`.
The two names identify the corresponding completed readback evidence.
`source-window.json` reports the allowed source range for each voltage
criterion at U12.6 relative to U11.8. It interpolates the two lower extrema
and the two upper extrema separately. When both endpoints meet a limit,
the interpolation stops at the tested source bound. A zero shift window
then means the entire tested spread fits with no extrapolation.
A negative width means no overlap
in this approximation. It provides no regulator tolerance or lifetime
guarantee.
Add `--midpoint "$INTERIOR_SOURCE_DECK"` to check the fitted envelopes at
an independently simulated intermediate voltage on the same capture and
solver. Use `--output "$POWER_OUT/source-window-stock.json"` for a separate
stock-solver comparison if both endpoints are available.

## Current density

Use [GF180 design manual §14.2, tables 14.3 and 14.4](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html).
The screen compares the five-cycle mean absolute current against the
unidirectional 85 °C values. M1–M4 use 2.09 mA/µm, thick M5 uses
4.5 mA/µm and each via cut uses 0.58 mA. Both supply rails and both SRAM
current shapes at early skew are checked for standard Q8, Q8 step and Q1.
A separate artificial 100 mA busy-logic DC case excludes SRAM activity.
RMS is an upper bound used only to exclude branches that cannot win.

The resistance graph merges terminals and contains diagonal shortcuts
within cells. The physical M1 check integrates signed via and cell currents
along each drawn 0.60 µm row, checks KCL at both ends and verifies the
winning cut in GDS. The raw graph ranking remains available. Higher metal
widths come from segment resistance and length. A GDS midpoint cross section
checks the winning edge on every layer. The nearest physical via array is
checked for available cuts at each winning group. Via multiplicity comes
from the nominal 4.5 Ω cut resistance with equal sharing assumed. Contact
counts at the heaviest cell show the physical geometry only. Individual
finger and contact crowding, intra-SRAM wiring, signal EM, I/O-ring EM,
125 °C lifetime and thermal feedback remain outside this screen.
