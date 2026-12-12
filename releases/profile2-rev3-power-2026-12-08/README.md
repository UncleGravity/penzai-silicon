# Staggered Rev 3 power studies · 8 December 2026

These studies use the [December 7 staggered layout](../profile2-rev3-stagger-2026-12-07/README.md) and its original model inputs. They explain how we selected the supply and package assumptions. Use the [Lean procedure](../../verification/electrical/power/lean.md) to review the working layout.

1. [Q8 readback](readback-feedback.md) compares a lumped capacitor with the distributed grid.
2. [Q8 writes](write-feedback.md) compares aligned launches with routed arrivals.
3. [SRAM and supply](supply-refinement.md) tests transistor-derived write currents, bond wires and voltage bounds.

## Two-way write check

Use the completed Q8 step capture, mesh and current files from the same
`POWER_BUILD` and `POWER_OUT`. Run in the physical shell with stock ngspice
47. Use the archived calibration for this layout.
The small external archive holds the routed channels, calibrated TI
drivers, launch timings and wire matrices for this specific revision.
`write_drives.py` checks the inputs against the layout, boards and models.
Keep the existing capture directories intact and use fresh destinations.

```sh
a=verification/electrical/power
out="$POWER_OUT/write-review"
export WRITE_DRIVES="$out/drives"
python3 "$a/write_drives.py" --restore artifacts/studies/write-feedback-rev3/write-drives.tar.gz
python3 "$a/write_feedback.py" "$out/routed-long-low" --bias low --launch slow-min --profile high --index 2
python3 "$a/write_feedback.py" "$out/routed-stress" --bias stress --launch fast-min --index 0
python3 "$a/write_feedback.py" "$out/aligned-stress" --bias stress --launch aligned --index 2
python3 "$a/write_replay.py" "$out/routed-long-low" "$out/routed-stress" "$out/aligned-stress"
```

Use `--bias high` for the unscaled 3.442 V source. The stress case adds
4.303% to the core and SRAM currents at that source. Routed cases include
the nominal board delay differences. The aligned control targets all
32 data midpoints 4 ns before the falling clock at the die. `--step 8
--guard 0.5` refines the nonlinear transient. On a completed run,
`write_feedback.py DEST --report` checks the original inputs and waveform
and regenerates the local supply and receiver reports. `write_replay.py`
independently integrates the original power grid using the measured wire
and pad currents. Its `--step` is a separate integration setting in ps.
