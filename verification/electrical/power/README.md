# Supply margin

**Finish a tile before uploading the next weights.** This 25 MHz stress test runs an 8 × 16 × 256 Q8 tile and writes 4 KiB of alternating zeros and ones to bank 1. Changing the host order from RUN → WRITE → WAIT to RUN → WAIT → WRITE costs 126 clocks (5.04 µs). Both complete the same computation and upload the same data.

| Host order | Lowest core | Highest core including feeds | Rail margins, low / high |
| --- | ---: | ---: | ---: |
| Wait first | 3.05928 V | 3.56901 V | +29.28 / +30.99 mV |
| Overlap | 3.03321 V | 3.59457 V | +3.21 / +5.44 mV |

The [carrier targets](../../../hardware/boards/shohin/README.md) are 3.4002 V core ±0.20% and 3.3741 V I/O ±0.25%. The model uses 1 µF per CoB capacitor. The limits are 3.030–3.600 V core and 3.000–3.630 V I/O. Each margin measures distance from those rail limits. Regulator fault and tracking checks are separate.

## Replay

Run from the repository root. `make power-check` needs only Python. It checks [saved samples](windows.csv) against the [layout and netlist](../../../releases/gf180mcu/manifest.json), counts cases and checks rail extrema, taps and solver convergence. If the local scheduling archive is present, it compares the underlying evidence too. A clean checkout can audit the table without simulating.

```sh
make power-check
nix develop --command make power-smoke
nix develop --command make power-full
```

The last two commands need the [physical toolchain](../../../nix/README.md), Python 3.14, the pinned PDK under `PDK_ROOT`, and three private directories under `artifacts/studies` or `POWER_STUDIES`.

- `shohin-p4-2026-12-15` holds the routed design, extracted models and the solver used for the reported results.
- `shohin-lab-rails-2026-12-15` holds the electrical corners and package inputs.
- `shohin-scheduling-2026-12-15` holds the stimulus, extraction helpers and original traces and results for comparison.

Set `POWER_SCRATCH` to an existing temporary volume with at least 62 GiB free. The default is the system temporary directory. Jobs check for 50 GiB of remaining space and remove their temporary files on exit. Each command verifies all three inventories before running private code, restores once, captures fresh powered-gate activity, checks the pin stream, re-extracts routed clock arrivals and window currents, then runs the coupled solver. The gate simulation and power extraction run from this checkout. The private solver supplies its own model setup and calibration.

- **Smoke** repeats the two limiting wait-first windows. Warm starts at clock 4763 and cold at 1919.
- **Full** includes those windows in 14 main cases across seven starts, plus seven sensitivity cases and five overlap controls. Warm uses 60 °C, gold wire and late launch. Cold uses 15 °C, copper and early launch. The main cases use the 11 kÅ metal model. In the CSV, `alt` uses higher routing-file resistance, `halfL` and `halfH` widen both rails to ±0.5%, and `altL` combines the lower endpoint with higher resistance. `fullserial` waits first. `full0` overlaps.
- Each run compares nine voltage extrema and the three sense margins within 1 µV. All 21 wait-first cases must pass. **Three overlap controls must reproduce excursions** at higher resistance or wider tolerance. A successful run confirms those excursions as well.

These are selected five-cycle windows at 2.5 ps resolution, with no extra VALID pulses for pacing. They reuse the extracted die, package, capacitances and device models. Agreement establishes reproducibility under these assumptions. It does not cover every workload, long transfers, paced traffic, 12.5 MHz operation, return traffic or bench behavior. Check those separately before changing the [board](../../../hardware/boards/shohin/README.md) or release assumptions.

## Evaluating a new carrier

1. **Replace the board network.** Check the actual bond map and common ground. Extract both positive paths, return paths, socket and contact impedances. Include regulator response, ramp and tracking, component tolerances, DC bias on all eight bypass capacitors and simultaneous loads. Use measured values for your carrier. The [single-supply fixture](../package/README.md) uses a different power network.
2. **Capture real activity.** Use the matching powered netlist, clock tree and SRAM current profiles. Cover concurrent writes, readback, simultaneous scaling and compute, plus serial transfers with one active row. Screen both clock edges and startup separately. Compare five complete cycles at 25 MHz (200 ns) and at 12.5 MHz (400 ns). Use the [clock widths for each bridge profile](../../../hardware/boards/shohin/host.md#link-timing).
3. **Sweep cheaply, then refine.** Vary source errors independently, bond material, grid resistance, effective capacitance and workload. Check local VDD minus local VSS at each logic and SRAM probe. Retain core feeds, I/O extrema and cross-domain differences separately. Use [distributed grid feedback](feedback.py) and [write feedback](write_feedback.py) as building blocks for nonlinear pad and package replays. Re-evaluate both launch polarities and the high-core, low-I/O corner.
4. **Check the solution.** Reject truncated traces, failed edge counts and numerical failures. Refine the timestep and independently integrate the measured currents with [read](feedback_replay.py) and [write](write_replay.py) checks. Compare matched low and high cases. Review quiet inputs, contact currents and [SRAM timing](../sram/README.md) before bench correlation.

## Single-supply control

[run.sh](run.sh) exercises the tied-supply fixture only. It needs the full physical shell, a compatible route and private `verified-models.tar.gz`, `power-drives.tar.gz` and `power-profiles.tar.gz` archives in `POWER_INPUTS`. Set `POWER_BUILD`, `POWER_LAYOUT` and a fresh `POWER_OUT`. Run `sh verification/electrical/power/run.sh` for all stages, or specify `prepare`, `capture`, `simulate`, `em` or `report` to resume with unchanged inputs. Python assertions must be enabled.

The [branch](branches.py), [row](rows.py) and [geometry](physical.py) checks compare metal and via current against the [85 °C design screens](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html). Inspect the most heavily loaded metal section or via in the GDS. A five-cycle screen cannot establish contact crowding, thermal feedback or lifetime.
