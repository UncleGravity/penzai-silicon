# Rev 3 Q8 write voltage study · 8 December 2026

> Historical staggered layout. See [Lean power qualification](../../verification/electrical/power/lean.md) for the working design.

The later [SRAM and supply comparison](supply-refinement.md) updates both the current waveform and the package assumptions. The numbers below preserve the earlier baseline.

**Keep the current layout for engineering.** The high-voltage failure came
from a timing error in the replay. The detailed write runs give **3.0087 to
3.5593 V** at the core. Only **8.7 mV** remains above the 3 V floor. Verify
the low-source margin before signing off.

## Results

| Launch | Source | Wires | SRAM profile | Core min–max, V | Run |
| --- | --- | --- | ---: | --- | --- |
| Fast-max | Low | Center | 2 | 3.0207–3.4069 | `routed-low` |
| Slow-min | Low | Long | 2 | 3.0087–3.4003 | `routed-long-low` |
| Aligned | Low | Long | 2 | 3.0087–3.4003 | `aligned-low` |
| Fast-min | High | Center | 0 | 3.1700–3.5520 | `routed-nominal` |
| Fast-min | High + extra current | Center | 0 | 3.1583–3.5567 | `routed-stress` |
| Fast-min | High + extra current | Center | 2 | 3.1560–3.5593 | `routed-stress2` |
| Aligned | High + extra current | Center | 2 | 3.1546–3.5593 | `aligned-stress` |

The lowest point was at 12.735 ns on SRAM bank 1, byte 2, at
(2900.2, 924.5) µm. Local VDD was 3.13686 V and VSS was 0.12812 V.
It precedes the first data transition. The aligned and routed long-wire
cases gave the same minimum to within 0.001 mV. Changing data launches
alone cannot remove this first dip. The next four cycles in the aligned
case stayed above 3.011 V. The highest point was in logic at 16.606 ns.

All nine full runs, including two finer repeats, passed the 170 expected
receiver transitions per run. At the receiver outputs, data midpoints
preceded the next rising clock midpoint by at least 16.15 ns and followed
the previous one by at least 17.62 ns. These are observed separations.
Static timing also accounts for internal routes and clock-tree delays.
The I/O ring spanned 3.1422–3.5999 V. The largest die input excursions
were 153 mV below local ground and 151 mV above local supply, rounded up.
The screen is 300 mV in either direction.

## What would exhaust the margin?

Three more two-way simulations isolate the first 18 ns of the long-wire,
slow-min case. The unscaled minimum agrees with the full 200 ns run
within 0.001 mV. Each trial scales logic and SRAM current together while
the receivers respond to rail motion.

| Additional current on top of the modeled low-source load | SRAM minimum | Time below 3 V |
| --- | ---: | ---: |
| None | 3.00874 V | 0 |
| 3% | 3.00016 V | 0 |
| 4% | 2.99731 V | 0.159 ns |

At 4% the lowest logic probe was still at 3.00290 V. The SRAM crossed
the screening floor. These are hypothetical load errors. They establish
sensitivity, not the probability of a fault. Separately, imposing 0.300 Ω
on each of the six core bonds with the measured pad currents held fixed
gave 3.00350 V. That case uses the independent linear replay.

Verify the minimum delivered voltage and bound the bond and contact
impedance. Check the SRAM write current near this edge against a
transistor-level waveform at the local supply. Keep the current clock
gating and FPGA launch pattern while those uncertainties are open.
Neither a change in the FPGA launch pattern nor another physical build
is justified by the old high-source peak.

## Why the previous write peak changed

The VCD timestamps start at a rising clock edge. The logic and SRAM current
traces put that edge **10 ns** into the first cycle. The old replay treated
both origins as zero. This clipped the first rising clock pulse and shifted
the later pad currents relative to compute. The routed clock insertion delay
is 4.13911 ns, so the first clock midpoint at the die belongs at 5.86089 ns.
The first falling clock follows 23 ns later. Each data bit has its own offset
from that falling edge. The hardware captures and FPGA bitstream are unchanged.

Six checks reproduced the archived core envelopes and feed samples exactly.
Changing only the time origin reduced the aligned, extra-current peak from
**3.606135 to 3.558950 V**. With fast-min FPGA launches and profile 0 the
equivalent peak went from **3.602120 to 3.558808 V** before adding board
flight-time differences. The old above-limit result is superseded. The
normal replay and the READY proxy now use the same register origin.
A periodic start also uses the first pair of alternating words so the
preceding word has the correct polarity.

## How the detailed check works

The powered netlist writes five alternating all-zero and all-one words to
bank 1 while Q8 compute runs. The selected interval covers cycles 917–921
at 25 MHz. The simulation begins at DC equilibrium with all data inputs
high. It covers five complete 40 ns cycles. It includes every clock edge
and all 160 data transitions. The two-way solve uses stock ngspice 47
and the Rev 3 staggered layout with DEF hash beginning `a4039b4db1963958`
and powered netlist hash beginning `859fade38e479a81`.

* Each of the 32 data paths and the clock has its own routed path, TI
  driver, bond, extracted pad circuit and internal capacitive load.
  The carrier, socket, 16 supply wires, 33 signal wires, 1,176 mutual
  terms and 72-site I/O ring are coupled to the core. The pad transistors
  respond to supply movement and the resulting currents feed back into it.
* The power grid retains three VDD and three VSS feeds, 148 ports per rail
  and all 136 RC modes with 2.246 nF distributed capacitance. Local voltage
  is VDD minus VSS at each of 26,400 paired probes. The pad core terminals
  see the mean feed potentials and split their current equally over each
  rail's three feeds.
* Routed launch cases use the saved Vivado timings and nominal board
  delays, including the 300 mm ribbon. The aligned control targets a
  4 ns data lead on the falling clock at the die. The receiver check
  counts crossings at 30%, 50% and 70% of the moving supply and checks
  each bit at the five rising clock receiver midpoints.
* The high source is 3.442 V and the low source is 3.294495 V at U12 pin 6
  relative to U11 pin 8. Extra current multiplies the prescribed core
  and SRAM demand by 1.04303 on top of the normal logic allowance.
  The two early SRAM current profiles are 0 (`bank1b3`) and 2
  (`bank3b1-highc`). The long-wire case uses the higher-inductance profile.

## Confidence and scope

* Repeating the long-wire low and aligned stress runs at 8 ps maximum
  step with 0.5 ps minimum breakpoint spacing, versus 12 ps and 0.75 ps,
  moved the extrema by less than 0.004 mV. These repeats are `fine-low`
  and `fine-high`.
* Independent integration of the original grid with simulated pad and wire
  currents at 1.25 ps reproduced each extremum within 0.119 mV. The
  largest difference on the local SRAM and logic voltage envelopes was
  0.358 mV. Individual absolute feed voltages differed by up to 6.43 mV.
  The recovered local supply uses the paired rail difference.
* The reduced grid matched the original response from DC through 1 THz.
  The forcing fit stayed below 3 µA per feed and 0.003% charge error.
  Across six isolated channels, using 25 ps TI driver samples changed
  receiver timing by at most 2.03 ps and peak bond current by 0.136%.
* The corrected production regression passed 50 replays, 28 supply and
  FPGA launch controls and 18 physical rail checks. At 85 °C the most
  loaded M1 row reached 53.55% of its limit on captured activity and
  83.96% including the artificial 100 mA DC test.

This is a model of selected captures. Logic and memory current waveforms
and timing remain prescribed. The case combines TT core timing, FF85 SRAM
profiles, FF input pads at −40 °C and 85 °C conductors. Quiet outputs use
capacitive loads. The assumed 3.3 V buffer rail, equal fixture delays for
the data and clock buffers, socket, wire geometry and board parasitics
are sources of uncertainty. These checks do not establish bounds on all
workloads, temperatures or production assemblies.

[How to run the checks](README.md#two-way-write-check) ·
[Readback study](readback-feedback.md) ·
[Project status](../../docs/project-status.md)

Local evidence is under `build/verification/write-feedback-rev3`. The
per-run reports, control replays, full waveforms and hash records are
separate from the December 7 release. The small recovery archive lives
under `artifacts/studies/write-feedback-rev3`.
