# Shohin V2 with gated accumulator storage

**Use the gated, four-site layout for the next board study.** It keeps
25 MHz throughput and clears the local voltage target on the proposed
split supplies. Check the narrow high-side margin and return-line undershoot
with the new PCB before selecting a regulator setting.

This 32-lane variant runs the [Guard pipeline](../../pipeline/README.md).
Each clock can change one accumulator word. The [gating logic](../../../../../hardware/ip/accelerator/pipeline/accumulator-clock.patch)
divides the two rows of 16 words into eight groups. On the falling edge it opens
the clock for the group that can receive the next write. Four words see the
next clock edge, or none when idle. The original word enable still decides
whether data changes. The ISA, SRAM, results and cycle counts stay the same.

## What changed on the die

| Full-chip result | Guard | Gated, mixed fillers | Gated, four-site fillers |
|---|---:|---:|---:|
| Mapped logic, mm² | 1.0073 | 0.9889 | 0.9889 |
| Routed logic, mm² | 1.2373 | 1.2126 | 1.2126 |
| Registers | 6,288 | 6,296 | 6,296 |
| 25 MHz setup, ns | +2.619 | +1.313 | +1.313 |
| 25 MHz hold, ps | +78.7 | +80.5 | +80.5 |

Area excludes SRAM, pads and fillers. The die size stays fixed. Both gated
layouts pass all nine extracted timing corners, the clock and pad checks,
OpenROAD routing DRC and antenna checks. At 25 MHz the tightest gate
setup and hold margins are +11.52 and +0.627 ns. The minimum pulse margin
is +10.648 ns. The clock tree needed physical repairs to get here.

A filler occupies empty placement sites and can provide local capacitance.
The mixed layout has 16,914 four-site, 12,671 eight-site and 12,835
sixteen-site capacitor cells. Splitting the same strips into 93,596 four-site
cells raises the modeled 1 GHz capacitance from 389 to 756 pF. This is
specific to the cells' frequency response. Both layouts have identical
extracted signal parasitics for all 45,932 nets at minimum, nominal and
maximum wire RC. The GDS comparison verified the remaining cell hierarchy,
placement, shapes and text. Both engineering streamouts had the same
54 pre-fill density markers and no differences in the 92 checked categories.
After temporary seal and dummy fill, the density check passed on both.
Timing uses the routed layout before dummy fill.

## Work and energy

| Same full tile | Time at 25 MHz | Guard | Gated | Change |
|---|---:|---:|---:|---:|
| Q2 | 233.00 µs | 29.435 µJ | 27.792 µJ | −5.6% |
| Q4 | 320.36 µs | 40.038 µJ | 38.632 µJ | −3.5% |

These [estimates](energy.csv) combine nominal logic and SRAM energy with
the high-capacitance SRAM profile. Both layouts share one logic trace and
the same SRAM commands. The comparison excludes board energy, pad loads
and any change in capacitor leakage.

During five busy Q8 clocks the [standard cell estimates](cell-power.csv)
fall from 156.2 to 140.9 mW on writes and 179.2 to 163.6 mW on readback.
These are 200 ns averages with a 10% current allowance. Over the complete
busy intervals the changes are +0.97% and −1.18%, respectively.

## Supply margin at 25 MHz

The proposed board supplies 3.430 V to the core and 3.300 V to I/O, each
with ±0.5% total error ahead of the inductors. Ground is shared. The
logic and SRAM target is 3.030–3.600 V, including 30 mV above the 3.000 V
timing corner. The highest voltage across any of the three supply pairs
at the die is an additional check.

| 32-lane layout | Fixed capacitance, local V | Fitted capacitance, local V | Highest die pair, V |
|---|---:|---:|---:|
| Guard, mixed | 2.9993–3.6022 | 3.0295–3.5601 | 3.6118 |
| Guard, four-site | 3.0293–3.5828 | 3.0521–3.5665 | 3.5924 |
| Gated, mixed | 3.0535–3.6016 | 3.0809–3.5591 | 3.6105 |
| Gated, four-site | 3.0744–3.5811 | 3.0913–3.5639 | 3.5901 |

The [matched sweep](rail-screen.csv) covers 64 cases per capacitor model per layout
across two Q8 bursts, source tolerances, bond and launch conditions,
four SRAM profiles and two grid resistances. The first model fixes capacitor
values at 1 GHz. The second models losses versus frequency. The gated
four-site minimum occurs during readback at 52.62 ns. The maximum occurs
during a write at high supply bias. The worst local low and high margins
are 44.4 and 18.9 mV relative to the target. The die-pair peak has only
9.9 mV left. Untested activity may exceed these ranges.

With [long abutted capacitor rows](filler-stress.csv) and deliberately
mismatched capacitor and current corners, the four-site range widens to
3.0663–3.5896 V locally. A die pair reaches **3.5986 V**. This sensitivity
test leaves only 1.4 mV at that pair. It is a reason to verify the regulator
and package assumptions on the actual board.

The [80 additional cases](windows.csv) cover Q2 and Q4 activity and
another Q8 burst. The four-site layout spans 3.1023–3.5407 V there.
The separate Rev 3 shared-supply screen on the mixed layout still drops
to 2.949 V. The split-supply proposal relies on a redesigned board.

The [nonlinear readback check](read-spice.csv) used transistor-level pads
and the distributed grid. At the worst low-side condition, the gated
four-site case reached **3.07266 V** locally and **3.07479 V** at SRAM.
With the same fillers, Guard reached 3.02866 V locally. All sampled bits
and threshold crossings passed. The remote receiver still dipped to
−0.362 V. Review the return-line termination and input limits on the
new motherboard before treating the link as electrically qualified.

The [six nonlinear write simulations](write-spice.csv) span 3.09955–3.58044 V
locally for the four-site case and 3.05390–3.60009 V for mixed. All six
passed the digital and numerical checks. The independent integration
agreed within 0.25 mV. The 0.09 mV local excess on the detailed mixed
write is smaller than that numerical uncertainty, but the mixed die pair
peaked at 3.60851 V and the matched local sweep also exceeded 3.600 V.

The [85 °C current-density screens](currents.csv) cover seven activity
windows plus the six split-source writes. The most stressed Metal1 row
reached 64.6% of its limit with four-site capacitors and 66.4% with mixed.
Upper metal and via estimates stayed below 36%. This is a burst check
using the shared grid geometry. It excludes subcell current crowding.

## Conservative operation and chip arrays

Set the bridge's build-time quarter-cycle divider to 2, use one 16-lane
row per job, and separate host transfers from execution. This gives the
existing interface a 43 ns high / 37 ns low clock. The die checks at
12.5 MHz give +27.079 ns setup and +80.5 ps hold. No second-row MAC or
accumulator clock pulsed during single-row compute.

The [200 conservative cases](rail-screen.csv) cover separate writes, reads,
peak MAC activity and overlap between compute and scaling. The overlap is
the limiting burst.

| Fill | Local V | Rising half minimum, V | Falling half minimum, V | Highest die pair, V |
|---|---:|---:|---:|---:|
| Mixed | 3.0726–3.5810 | 3.0726 | 3.0831 | 3.5921 |
| Four-site | 3.0984–3.5626 | 3.0984 | 3.1244 | 3.5724 |

These results cover steady operation. Cold single-row execution passed
functional checks with the same clock counts across 5,340 cycles. The
power capture used an unmeasured two-row job first to initialize otherwise
unknown register values in simulation. The [power method](power.md#conservative-mode)
preserves pulse widths in the 400 ns replay. Cold power-up is untested.
The conservative schedule costs 2.65–2.80× in the shared-link workload.

| Chips sharing one link | 25 MHz, two rows | 12.5 MHz, serial rows |
|---:|---:|---:|
| 2 | 64.04 µs | 179.04 µs |
| 4 | 112.36 µs | 303.84 µs |
| 8 | 209.00 µs | 553.44 µs |

Each additional chip runs an additional job. Times include shared-link
traffic and compute. Both powered netlists returned the expected bytes.
The Penzai bridge passed five-format accumulation, five startup interruptions
and twelve recovery cases at each speed. The array test is digital.
The extracted die timing uses 5 pF and zero flight time. Simultaneous
load steps on one motherboard, package-to-package coupling and board
timing require the new carrier design.

## How to reproduce

- [Build and compare the two layouts](reproduce.md)
- [Replay the chip arrays, bridge and conservative clock](replay/README.md)
- [Recompute voltage, energy and current density](power.md)

The RTL regression compared 1,228 jobs over four seeds with Guard, including
stalls and aborts. The wire test compared 51,397 response bytes. Formal
checks cover SRAM ownership, fetch sequencing, scale order and the clock
group for every scaler retirement. Equivalence passed across all 6,296
registers for both layouts. This is an engineering experiment. The default
design, hardened release and board files are unchanged.
