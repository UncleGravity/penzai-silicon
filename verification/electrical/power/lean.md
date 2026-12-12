# Lean power qualification

## Results at 25 MHz

The measured-current write reaches **3.010326 V**, about 10.3 mV above the
3.0 V floor. The low point is in logic at (2689.15, 1324.21) µm, 73.93 ns
into the five-write burst. Local VDD was 3.127866 V and ground was
0.117540 V. Treat this as a simulation margin for the stated supply,
wire and activity assumptions.

| Two-way case | Core minimum | Core maximum |
| --- | ---: | ---: |
| Low source, routed writes, measured SRAM current | 3.010326 V | 3.347586 V |
| Low source, routed writes, older SRAM current | 3.003154 V | 3.348888 V |
| Low source, simultaneous launches, older SRAM current | 3.000114 V | 3.348888 V |
| High source, routed writes, scaled current | 3.150257 V | 3.546225 V |
| Low source, readback with D31 high | 3.039601 V | 3.385248 V |
| High source, readback with D31 high | 3.187123 V | 3.533891 V |
| High source, readback with D31 low | 3.187112 V | 3.534084 V |

The high-source readback checks use the distributed core grid and the
actual held data bit. The clock input transistor `xin1.x62` had the highest
thin-oxide gate stress. Its absolute gate-to-source peak was 3.546421 V
with D31 high and 3.546558 V with D31 low. A single-capacitor substitute
for the core gave 3.645334 V and 3.645497 V respectively. Keep those
diagnostics separate. To check the peak on a new run, inspect
`stress.input_thin` in each feedback directory's `summary.json`.

The simultaneous-launch result is **marginal**. Its 0.114 mV headroom
is smaller than the independent replay difference of 0.164 mV. An earlier
fixed-pad-current approximation with the same stacked supply loss reached
2.995981 V. The routed low-source data offsets span −4.677 to −4.101 ns.
Forcing every channel to −4 ns removes this spread. Keeping those aligned
pad currents fixed and substituting measured byte currents gives 3.006784 V.

All four write simulations passed the 170 receiver transitions and
current-balance checks. Independent integration reproduced their extrema
within 0.186 mV. At fixed pad currents, adding four cycles of prior activity
gave 3.009046 V on the guarded source and 3.014521 V with the board trim.
Retaining the older falling-edge SRAM pulse gave 3.002748 V.

The 20 standard package screens bottomed at 3.006971 V. The separate
warm-reset core screen reached 3.037807 V. The 85 °C peak fractions of
the current-density limits were 78.09% on drawn M1 rows, 43.19% on
upper metal and 27.96% on vias, including the artificial 100 mA case.
The abstract M1 graph reports 170.26% because it merges cell terminals.
The [drawn-row check](README.md#current-density) integrates the actual
0.60 µm rail and checks its geometry in the filled GDS. Individual
contacts, SRAM internals and 125 °C lifetime remain unqualified.

## Reproduce the checks

Start in the physical Nix shell with the restored Lean candidate, its three
SPEFs, the matching filled GDS, GF180 PDK `90e033ba` and stock ngspice 47.
Use the reviewed motherboard and CoB. Keep each review in a fresh directory.
The common input archives remain in `artifacts/releases/lean-dec9/inputs`.

```sh
a=verification/electrical/power
export POWER_BUILD="$PWD/build/asic/profile2-lean-dec9"
export POWER_LAYOUT="$POWER_BUILD/candidate"
export POWER_OUT="$PWD/build/verification/electrical/power/review-lean"
export POWER_INPUTS="$PWD/artifacts/releases/lean-dec9/inputs"
sh "$a/run.sh"
for case in routed-measured-guard routed-guard aligned-guard upper
do
    python3 -B "$a/lean.py" "$case" --simulate
done
```

Omit `--simulate` for a quick comparison of the regenerated decks against
the originals. The command loads `artifacts/releases/lean-dec9/inputs/power-lean-cand3.tar.gz`
after checking its SHA-256. It uses a release-specific driver calibration,
the two-way solver, the extracted upstream network and the effective
write-current waveform. The same command with `--simulate` rechecks a
completed trace. If a run is interrupted, preserve that directory and
restart with a fresh review. The nonlinear results are under
`$POWER_OUT/lean/runs/<case>`.

For the [return-byte procedure](README.md#return-byte-check), point `IO` at
the matching 47 Ω package runs. The two-way checks use current profile 0.

```sh
out="$POWER_OUT/feedback"
for bias in low high
do
    sh "$a/run.sh" readback "$IO/routed-$bias-d311" q8-readback-high
done
python3 "$a/feedback.py" "$IO/routed-low-d311" "$out/low" --step 12 --minbreak 0.75
python3 "$a/feedback_replay.py" "$out/low" --step 1.25
sh "$a/run.sh" readback "$IO/routed-high-d310" q8-readback
for data in d310 d311
do
    check=12
    if test "$data" = d310
    then
        check=8
    fi
    for step in 10 "$check"
    do
        dir="$out/high-$data-$step"
        python3 "$a/feedback.py" "$IO/routed-high-$data" "$dir" --step "$step" --minbreak 0.5
        python3 "$a/feedback_replay.py" "$dir" --step 1.25
    done
done
```

Two high-source runs stopped when ngspice could no longer advance the
time step. The original D31-high run stopped at 93.31 ns (12 ps, 0.75 ps
breakpoint spacing). D31 low stopped at 111.33 ns (12 ps, 0.5 ps spacing).
Both partial traces are excluded. At 0.5 ps spacing, D31 high converged
with 10 and 12 ps maximum steps. D31 low converged with 8 and 10 ps.
Each pair agreed on core extrema within 0.19 µV and on the peak gate
voltage within 0.37 µV. No thin-oxide gate-to-source, gate-to-drain or
gate-to-bulk magnitude exceeded 3.6 V in the four complete simulations.

## Reset routing change

The 47 Ω reset route keeps the original data and clock calibration. Every
other track, via and pad location is unchanged. The seven upstream supply
taps give identical resistances. Replacing all 81 motherboard branches in
the package model moved local voltage extrema by at most 0.367 µV across
the five profile-2 captures. The release overlay therefore retains the
original write model and records this sensitivity. The six-wire core
control uses the re-extracted board matrix. Both readback simulations
include the new 47 Ω reset route. Six fresh powered captures reproduced
the same gate events, all five grid models and all 20 current arrays.
Each of the four write decks matched byte for byte, so the original raw
SPICE traces could be checked against the regenerated inputs.

## What the inputs represent

* The 25 MHz clock has a 23 ns high phase. All five powered capture
  windows start 10 ns before the first pad rise. The rising and falling
  enables and SRAM commands are checked against each clipped VCD.
* The 32 data channels and one clock use new routed loads. The largest
  change from the preceding Lean layout was 6.1 fF. Each of the 33
  isolated calibrations and 33 common-grid checks used the updated load.
  The largest measured crossing error was 0.074 ps. This checks how
  accurately the drive waveforms reproduce the specified launch times.
  It does not bound board-model uncertainty.
* The active SRAM burst writes addresses 446 through 450 in bank 1 on
  cycles 850–854, alternating 00 and FF across all four bytes. All 648
  active-bank address and data timing checks passed at the nine routed
  corners. Minimum setup slack was 10.990 ns. The transistor simulation
  uses the fast minimum-RC lane-2 timing, a first local edge at 8.75566435 ns
  and the actual 52 address and data transitions. The 0.266 pF output load
  exceeds the maximum 0.189325 pF measured across all 128 outputs.
* Active and quiet FF85 simulations use the same initial state, the same
  59,873-device extracted byte and its 246,069 explicit capacitors. Both
  use the final Q8 step profile 2 minimum VDD minus VSS at bank 1 byte 2.
  The archived per-byte load is the measured active-minus-quiet current
  plus the phase-matched idle current. One waveform drives each of the
  four active bytes. The replay retains the other twelve bytes and all
  logic and clock currents. Re-running the release command reuses the
  measured waveform. The SRAM transistors are outside the two-way loop.
  All 40 written bits and 160 retention samples passed. The effective
  charge per byte averaged 66.45 pC versus the earlier 84.68 pC. A
  5.81 ps change in clock skew shifted the old waveform by up to 2.03 mA
  at individual samples without changing its integrated charge.
* The guarded low-source case uses long 20 µm 2N gold wires and a 3.285 V
  source with the upstream impedance uncompensated. This stacks about
  10.15 mV more loss than the 3.290 V reference at 50 mA, including some
  eFuse loss a second time. The upper case uses 3.442 V, center 25 µm
  copper, fast launches and 4.303% additional prescribed current.
  The aligned control imposes a common −4 ns data offset.
* Each nonlinear write simulation uses 49 coupled wires, all 1,176
  mutual terms, an 8 ps maximum step and the distributed grid. Check
  all 170 receiver transitions, I/O levels, current conservation and
  initialization of the upstream capacitors. The independent 1.25 ps
  integration must reproduce the two voltage extrema within 0.35 mV.
  The additional supply and history variations reuse pad currents and
  are reported separately in `fixed-current.json`.
