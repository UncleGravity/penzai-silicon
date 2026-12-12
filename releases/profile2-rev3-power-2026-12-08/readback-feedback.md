# Rev 3 Q8 readback voltage baseline · 8 December 2026

> Historical staggered layout. See [Lean power qualification](../../verification/electrical/power/lean.md) for the working design.

Use the distributed two-way model for Q8 readback on the staggered 25 MHz
layout. The previous 3.6502 V peak came from a model that concentrated the
entire core capacitance at one node. The simultaneous package and grid
simulation stays within the 3.0–3.6 V core screen in the cases below.

## What changed in the simulation

The layout is `build/asic/profile2-stagger-dec7/candidate`. The DEF SHA-256
starts with `a4039b4db1963958` and the powered netlist with `859fade38e479a81`.
Both match the powered captures. No layout change is part of this comparison.

Stock ngspice 47 solves the 30-wire package, nonlinear pad circuits and
both on-die supply grids together. Three power and three ground bonds land
at separate feeds. The grid has 148 ports per rail and 136 placed
capacitances totaling 2.24557 nF. The pad core supply senses the average
of each rail's feeds and returns one third of the pad load to each.
The result uses local VDD minus local VSS at 26,517 paired probes with
D31 low and 26,495 with D31 high. The average bond voltage can differ
from the voltage available at a cell.

The powered capture computes Q8 while the host reads the inactive bank.
The return sequence is 00, 00, FF, 00, 00. The analog window covers both
byte transitions over 61 ns. The normal run includes about 81.9 ns of
preceding core demand with I/O held at initial levels. The DC-start control
begins at the first sample of the bus window.

## Baseline

| Source | D31 | Start | Local core min–max | Run |
| --- | --- | --- | --- | --- |
| 3.294495 V | High | Prior activity | 3.0334–3.3887 V | `lb1` |
| 3.442 V | High | Prior activity | 3.1810–3.5379 V | `hb1` |
| 3.442 V | Low | Prior activity | 3.1810–3.5380 V | `modal/run` |
| 3.442 V | Low | DC | 3.1779–3.5405 V | `cb8`, `cold-sp` |

These rows use SRAM profile 0, the most demanding profile in the
earlier sweep. The low point occurred at an SRAM probe 10.12 ns into
the window. The warm peak occurred in logic at 14.65 ns. The local
margins were **33.4 mV above the floor** and **62.0 mV below the ceiling**
with prior activity. Including the DC start leaves 59.5 mV at the top.
All rows passed bus checks. The I/O ring spanned 3.1056–3.5371 V.

The low-source, D31-low run reached 3.0335–3.3889 V and is diagnostic.
The additional high-source, D31-low runs with SRAM profiles 1, 2 and 3
peaked at 3.5245, 3.5330 and 3.5137 V. Only profile 1 of those three
passed the direct model's internal numerical check. This is a targeted
comparison of the limiting cases, with partial coverage of the other
profiles.

## Why the peak changed

At 3.442 V with D31 low and SRAM profile 0, the original nonlinear,
single-capacitor run spent 4.610 ns above 3.6 V. The matched distributed
DC-start run reached 3.5405 V with zero time above 3.6 V. The change
was about 110 mV. In a separate control, replaying the same prescribed
pad currents with the same load and starting state gave 3.6500 V with a
single capacitor and 3.5401 V with distributed capacitance. That isolates
the grid representation as the dominant source of the discrepancy.
Closing the feedback loop shifted the distributed DC-start peak by less
than 0.5 mV. With preceding activity the corresponding one-way peak was
3.5382 V.

## Numerical checks

Of 14 completed simulations, seven passed all three checks. Seven
passed voltage and bus checks but remain diagnostic due to current
balance. Fourteen earlier attempts stopped before the end of the
transient. One redundant slow run was stopped manually. None of
these incomplete traces contribute to the results.

* The direct model uses all signed terms in the two reduced grids.
  The KLU solver used 8–12 ps maximum steps with 0.5–1 ps minimum
  breakpoint spacing. A DC-start SPARSE repeat with default breakpoint
  handling reproduced the KLU peak within 0.003 mV. Incomplete simulations
  were excluded.
* The direct model checks current balance between the two rails at
  every internal port. A residual of 1 µA or more at any point makes
  a run diagnostic. This is a numerical quality threshold. The 8, 10 and
  12 ps high-source, D31-low runs each tripped it at one to three samples.
  Their peaks agreed within 0.002 mV. The 8 ps low-source, D31-high
  repeat was also diagnostic. No threshold was relaxed.
* A second formulation used all 136 RC modes with a six-terminal
  equivalent in SPARSE. Its admittance and load transfer were checked
  against the original grid at nine frequencies, from DC to 1 THz.
  Feed current imbalance was below 0.05 nA for the simulated sources.
  The sampled approximation to the prescribed source contributed less
  than 2.8 µA per feed. The independent low and high extremes agreed
  with the direct runs within 0.002 mV. The modal circuits use the
  same physical assumptions, so agreement tests numerical accuracy.
* Reintegrating the measured bond and pad currents with the original
  load samples in a separate solver gave steadily closer extrema. On
  `lb1` and `hb0`, maximum errors fell from 0.42 mV at 5 ps to 0.23 mV
  at 2.5 ps and 0.14 mV at 1.25 ps. Individual feed waveforms differed
  by up to 4.11 mV at 1.25 ps across the completed runs.

## Scope and next decision

These are engineering estimates for the recorded activity, nominal wire
geometry and assumed socket and board parasitics. The pad transistors
respond to rail motion. The logic and SRAM current profiles, launch times
and the pad-current split remain prescribed. The other 31 host data inputs
use quiet pad loads. The model does not establish limits for every package,
pattern, temperature or process corner.

Keep the current ASIC for this comparison. The [Q8 write study](write-feedback.md)
now covers all 32 data drivers and the clock. It corrects a 10 ns time-origin
error in the earlier write replay. The readback study uses its own clock
alignment and its results are unchanged.

[Run instructions](../../verification/electrical/power/README.md#two-way-readback-check) ·
[Engineering decision](../../docs/project-status.md)

The local study directory is `build/verification/feedback-rev3`.
Its `summary.json` records layout hashes, completed runs, exclusions,
replay errors and checks. Each completed run contains its deck, solver
log, inputs, waveform, voltage envelopes and a hash-checked report. Regenerate the
primary cases from the routed decks under
`build/verification/stagger-harden-dec7/io` and the neighboring `power`
captures. See the local `REPORT.md` for the independent modal reproduction
commands. The saved release is unchanged.
