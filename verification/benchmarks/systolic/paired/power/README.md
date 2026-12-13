# Powered tile and supply checks

For the repaired V2 route, use the [coupled power review](nonlinear.md)
and the [board supply comparison](envelope.md).
The comparisons below use earlier routes and a reduced voltage model.

## Tile energy and supply margin

The [powered tile tests](energy.csv) used 8×32 outputs and included
one concurrent 4 KiB host write. They measure RUN through WAIT. The
estimates include logic, the clock tree and SRAM. I/O, the FPGA, regulators
and the rest of the speech model are outside this energy comparison.

| Work | Release | Streamed | Cached |
|---|---:|---:|---:|
| Q2, K256 | 38.69–38.76 µJ | 36.13–36.25 µJ | 34.14–34.17 µJ |
| Q4, K256 | 59.78–60.02 µJ | 52.98–53.01 µJ | 50.25–50.30 µJ |
| Q2, K128 | 21.41–21.46 µJ | 19.78–19.92 µJ | 18.79–18.89 µJ |
| Average core power, Q2 K256 | 83.3–83.5 mW | 98.1–98.4 mW | 94.0–94.1 mW |

The cached design wins this short tile test. A complete speech run also
loads accumulated outputs across tiles. Streaming hides some of that work,
which is why it wins the broader latency comparison.

### Worst supply windows

The [voltage screen](supply.csv) combines extracted switching activity
with a distributed grid, bond wires, the existing socket, the board supply
and voltage-dependent pad currents. Values below use routed launch offsets
and a conservative 3.285 V source. They cover selected five-clock windows.
The core floor is 3.000 V.

| Local core minimum | Release | Streamed | Cached |
|---|---:|---:|---:|
| Q2, K256 | 3.0041 V | 2.9976 V | 2.9641 V |
| Q4, K256 | 3.0043 V | 2.9975 V | 2.9639 V |
| Q8 simultaneous data-bit changes | 3.0029 V | 2.9968 V | 2.9626 V |

The worst routed Q8 dip is on the falling edge. Of the streamed design’s
288 mV drop, 136 mV is on the die, 131 mV is across bonds and 21 mV is
upstream. A separate artificial test with aligned launches reached
2.9920 V streamed and 2.9563 V cached. The [hold repair spot checks](localroute.csv)
changed the streamed minimum by less than 0.01 mV. After repair, the
corresponding cached Q8 minimum was 2.9628 V, a change of +0.13 mV.
The [calibration table](calibration.csv) gives the differences against the
release for the same four replay conditions.

On the streamed Q8 peak, adding three socket capacitors recovers 0.53 mV.
A separate low-resistance feed recovers 4.25 mV. Tighter source regulation
has a larger effect. The comparisons below hold the upper bound fixed,
leave the CoB untouched and use the same receiver loading.

| Q8 routed launch | Streamed | Cached |
|---|---:|---:|
| Existing 3.290 V trim at 50 mA | 3.0069 V | 2.9728 V |
| 3.320 V source minimum, scaled charge | 3.0287 V | 2.9942 V |

The cached design reaches 3.021 V at a 3.350 V minimum. The 3.442 V upper
source produced core and I/O peaks of 3.536 / 3.486 V for streamed and
3.541 / 3.481 V for cached. These are below the 3.600 / 3.630 V ceilings
on the tested windows. These bounds exclude regulator tolerances, startup
and the unmodeled parts of a new PCB.

The [reduced model](README.md) updates pad currents with solved
voltages. Logic and SRAM use prescribed current pulses. Compared with
the [nonlinear release replay](calibration.csv), the Q8 low-side
prediction differs by 0.26–1.72 mV on routed cases and 3.67 mV with
artificial alignment. These differences do not bound the error on new
layouts. The dip near 3.0 V calls for more margin and a full nonlinear
check on a repaired layout. It does not establish a silicon failure.

## Reproducing the checks

Set `scratch` to the absolute path of a writable build directory first. Run from the repository root in the GF180 shell used for the physical builds. The local release inputs under `artifacts/releases/lean-dec9/inputs`, board references, and PDK 18519922 are required. Use a separate work directory per layout. Keep the source tree read-only. Each analysis requires 30 GiB free at launch.

```sh
power="$PWD/verification/benchmarks/systolic/paired/power"
export PYTHONPATH="$PWD/verification/electrical/power"
export POWER_BUILD="$scratch/physical/streamed"
export POWER_LAYOUT="$POWER_BUILD/drt0"
export POWER_OUT="$scratch/power/streamed"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

python3 "$power/supply.py" init
python3 "$power/activity.py" q2
python3 "$power/activity.py" q4
python3 "$power/activity.py" q2 --k 128 --energy-only
python3 "$power/supply.py" q2_tile256 --indices 0 1 2 3
python3 "$power/supply.py" q2_tile256 --indices 2 --scenarios upper
```

The experimental layouts use the first detailed route, before extra antenna repair passes. Use `$POWER_BUILD/candidate` for the frozen release. Select the release or other candidate by changing all three `POWER_*` settings. Run initialization once per new workspace. Read `captures/<case>/energy.json` and `<case>/coupled-*/rail.json`. [Spot checks of the locally rerouted hold fix](localroute.csv) use a new output directory and `POWER_LAYOUT="$POWER_BUILD/localroute"`. The Q2 and Q8 spot checks cover the streamed revision. Cached uses Q8 only. A low rail is recorded in the result, so a successful script exit alone does not imply an electrical pass.

## What is measured

The powered 25 MHz gate simulation runs an 8×32 output tile from RUN through WAIT, including a concurrent 4 KiB host write and 35 clocks of protocol overhead. The existing test checks actual outputs and readback. In the energy table, columns containing `with` count SRAM commands coincident with a rising edge on the MAC or floating-point clock. These are subsets of the corresponding bank totals. The experiment moves the dump markers only in a temporary copy of the stimulus. It checks every rising-edge SRAM command against the end-of-tile counter.

Energy includes gate-level logic switching, the clock tree, transistor-calibrated register energy and 16 SRAM byte macros. Each observed 32-bit operation charges four active bytes. The remaining byte clocks use idle current. The two SRAM profiles give separate estimates. The figures exclude operand preload, result download, external I/O, FPGA and regulator losses. Logic uses typical 3.3 V, 25 °C and nominal routed parasitics. For comparison, average core power in mW is 1000 times total µJ divided by duration in µs. The SRAM range reflects two profiles, not a confidence interval.

The separate Q8 step check uses 8×16×256 and a concurrent 4 KiB write alternating all zeroes and all ones. It captures only the transfer interval to match the frozen nonlinear reference. Q8 tests supply stress and is excluded from tile energy comparisons.

Both tile formats use random data with seed 20261202 and 32-element weight scaling groups. The primary rail window is the busiest five clocks by non-clock scalar toggles. To inspect another window, choose a label from `captures/<case>/census.json`. Additional windows prioritize overlap count, then switching, within periods that contain only modeled pad transitions (clock, payload and READY). The primary window is unfiltered. For example, the streamed design can scale and write partial sums together.

```sh
python3 "$power/activity.py" q2 --window b3-write-fp
python3 "$power/supply.py" q2_tile256_b3-write-fp --indices 2
python3 "$power/supply.py" q2_tile256 --indices 2 --scenarios trim stress lower-r bypass both split plus35 upper
```

## Interpreting the rail model

The model couples distributed VDD and VSS, the socket and board network, mutual bond inductance and receive-pad currents. A first-order response to each of four local supply voltages comes from ±80 mV ngspice perturbations of the extracted pads. Each iteration updates the receive-pad current from the solved rails until the largest rail change is under 10 µV. Logic and SRAM use prescribed waveforms. This approximation retains a fixed receiver load and reuses low-bias derivatives at the upper source. READY uses a scaled template there.

| Scenario | Model |
| --- | --- |
| `stress` | 3.285 V before the upstream impedance, long 20 µm gold wires, slow routed launches. Includes a deliberately stacked switch loss. |
| `trim` | 3.290 V at a 50 mA operating point, same impedance. |
| `lower-r`, `bypass`, `both` | 45 to 10 mΩ switch path, three added 100 nF capacitors on J1 with 0.5 nH and 10 mΩ each, or both. The eight CoB capacitors stay at 47 nF. |
| `split` | Sensitivity with separate 10 mΩ feeds to J1 pins 9, 62 and 46, keeping the shared return and all socket parasitics. |
| `center-cu` | Change just the bond model to center-length 25 µm copper. This is a package sensitivity, outside the motherboard design. |
| `plus35` | Raise the low source by 35 mV and scale switching charge proportionally. The suffix gives the shift in mV, so `plus25` is a 3.310 V source. This assumes tighter regulation with the upper bound unchanged. |
| `upper` | 3.442 V, center 25 µm copper wires, fast routed launches, 4.303% extra current. |

Indices 0 and 1 select the first SRAM profile at early and late arrival bounds. Indices 2 and 3 do the same for the high-capacitance profile. Logic, register and clock currents have a 10% guard and hot grid resistance is scaled by 1.28. Each result covers a finite five-cycle burst starting at DC equilibrium. The selected windows and simplified feedback cannot certify arbitrary traffic, regulator transients or a new PCB. Clock and logic edge histograms estimate timing by activity and do not reproduce individual glitches. The three voltage-drop columns use the mean of three core supply and return connections at the time of the worst dip. The sum is source voltage minus minimum local voltage. The individual terms depend on this choice of reference points.

## Calibration

Use the frozen release and `python3 "$power/activity.py" q8-step`. Run `supply.py q8-step` with default settings, `--measured`, `--skew aligned`, and `--scenarios upper` separately. Each uses index 2 and the 5 ps default. The artificial aligned run forces every data input to launch 4 ns before the falling clock. Compare with the original transistor-level [Lean evidence](../../../../../verification/electrical/power/lean.md). Only that frozen Q8 write case has the matching measured byte waveform. The routed guarded Q8 minimum differs by 0.26 mV. In the artificial aligned case the model undershoots by 3.67 mV and reverses the 3.0 V result. The largest I/O discrepancy here is 15.8 mV. These observations help interpret near misses and do not bound errors on a different layout. No empirical offset is added to candidate voltages.
