# Supply margin

Run `python3 -B verification/electrical/power/screen.py` from the project root to check the [saved summaries](../../../releases/gf180mcu/manifest.json). It checks the recorded sample counts, rail extrema at both edges, numerical residuals and detailed write refinement. It reads aggregate data. No new simulation runs.

The [release record](../../../releases/gf180mcu/README.md) gives the CoB pin mapping and board constraints. The simulation assumes separate 3.411 V core and 3.430 V I/O sources with independent total error. These are model inputs. The engineering screens are 3.030–3.600 V at the core and 3.000–3.630 V at I/O. The slow timing corner is 3.000 V. The high-bias write leaves about 7 mV at I/O. Numerical agreement between two solver steps says little about regulator or package uncertainty.

## Evaluating a new carrier

1. **Replace the board network.** Check the actual bond map and common ground. Extract both positive paths, return paths, socket and contact impedances. Include regulator response, ramp and tracking, component tolerances, DC bias on all eight bypass capacitors and simultaneous loads. Replace the [fixture inputs](../package/README.md) and check the models against measurements.
2. **Capture real activity.** Use the matching powered netlist, clock tree and SRAM current profiles. Cover concurrent writes, readback, simultaneous scaling and compute, plus serial transfers with one active row. Screen both clock edges and startup separately. Compare five complete cycles at 25 MHz (200 ns) and at 12.5 MHz (400 ns). Keep the current pulse widths when the clock slows.
3. **Sweep cheaply, then refine.** Vary source errors independently, bond material, grid resistance, effective capacitance and workload. Check local VDD minus local VSS at each logic and SRAM probe. Retain core feeds, I/O extrema and cross-domain differences separately. Use [distributed grid feedback](feedback.py) and [write feedback](write_feedback.py) as building blocks for nonlinear pad and package replays. Re-evaluate both launch polarities and the high-core, low-I/O corner.
4. **Check the solution.** Reject truncated traces, failed edge counts and numerical failures. Refine the timestep and independently integrate the measured currents with [read](feedback_replay.py) and [write](write_replay.py) checks. Compare matched low and high cases. Review quiet inputs, contact currents and [SRAM timing](../sram/README.md) before bench correlation.

## Reproduce the recorded study

The exact setup and the activity capture scripts are preserved in Git at `shohin-candidate-2026-12-14`. Use a scratch directory and the matching local release bundle. Keep the original archives untouched.

```sh
set -e
bundle="$PWD/artifacts/releases/shohin-v2-gated-2026-12-14"
(cd "$bundle" && shasum -a 256 -c SHA256SUMS)
scratch=$(mktemp -d)
git archive shohin-candidate-2026-12-14 | tar -x -C "$scratch"
mkdir "$scratch/evidence"
tar -xzf "$bundle/evidence.tar.gz" -C "$scratch/evidence" power
```

Read `verification/benchmarks/systolic/delivery/banked/power.md` in that snapshot for capture preparation only. Restore the pinned PDK, routed build, host and private calibration inputs. Follow `evidence/power/README.md` for the actual split-rail sweeps and nonlinear runs. Its source endpoints supersede the exploratory values in the snapshot. The archived readback termination comparison changes only the eight return resistors. Repeat it on the new copper.

## Single-supply control

[run.sh](run.sh) exercises the tied-supply fixture only. It needs the full physical shell, a compatible route and private `verified-models.tar.gz`, `power-drives.tar.gz` and `power-profiles.tar.gz` archives in `POWER_INPUTS`. Set `POWER_BUILD`, `POWER_LAYOUT` and a fresh `POWER_OUT`. Run `sh verification/electrical/power/run.sh` for all stages, or specify `prepare`, `capture`, `simulate`, `em` or `report` to resume with unchanged inputs. Python assertions must be enabled.

The [branch](branches.py), [row](rows.py) and [geometry](physical.py) checks compare metal and via current against the [85 °C design screens](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html). Review the winning cut in GDS. A five-cycle screen cannot establish contact crowding, thermal feedback or lifetime.
