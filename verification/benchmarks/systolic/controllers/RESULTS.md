# Reusing weights on Shohin at 25 MHz

**The alternating 16-lane controller is the smallest useful change.** It uses
a weight twice, keeps single-position latency intact and cuts projected
speech time by 11.3%. The 32-lane version is the speed option at 30.4%,
with substantially more simultaneous current. Both beat the corresponding
systolic array on these K32 jobs. Adding local FP32 storage brings the
16-lane controller and bank to 0.405 mm², 61% larger than the matched baseline.
The wider pair takes almost twice that much area again.

The [RTL and test instructions](README.md) describe a future revision.
The released Shohin RTL, tapeout files and PCB are unchanged.

## Speech and Bonsai latency

Times cover **offloaded projections** in seconds, including the existing
transfer and scaling costs. The speech example is LibriSpeech 2902-9006-0006
(4 s). The two speech models use INT4 in different layers. Bonsai covers
seven projections from one block. None of these times is a whole forward pass.

| Controller | Conv INT4 | FFN INT4 | Mean time saved¹ | Bonsai 1 | Bonsai 8 | Bonsai 16 |
|---|---:|---:|---:|---:|---:|---:|
| One row, 1×16 | 18.686 | 18.677 | — | 0.489 | 3.105 | 6.093 |
| Alternate, 1×16 | 16.616 | 16.535 | 11.26% | 0.489 | 2.793 | 5.471 |
| Systolic, 2×8 | 17.474 | 17.398 | 6.69% | 0.624 | 2.924 | 5.733 |
| Alternate pairs, 2×16 | 13.026 | 12.995 | 30.37% | 0.489 | 2.228 | 4.340 |
| Systolic, 4×8 | 13.574 | 13.550 | 27.55% | 0.633 | 2.310 | 4.504 |

¹ Mean of percentage reductions over nine speech clips per model. The
one-row time comes from release RTL. Alternatives add the change in
MAC clocks measured against a matched one-row controller. The five blocks
share a read interface and gated local storage. They have no extra memory
port. Arbitration and external link traffic are held fixed.

[Counting all speech activations](check_schedule.py) accounts for INT4
zero skips. Its no-stall schedule matched 9,662 individual RTL jobs, with
105 comparisons across 21 workloads. Using only the stratified RTL samples
changed the speech MAC counts by at most 0.51%. The reference endpoint
matched CPU results for 147,202,048 speech outputs and 537,600 Bonsai
outputs. The prototypes were tested on integer panels plus 512 exact
floating-point updates per design with the release scaler. The [two-row study](../paired/README.md) tests the
16-lane schedule in the full endpoint and measures the change in scaling
and memory traffic as well.

## What changes on the die

For the four-second clip, reading each weight once per pair cuts weight
reads from 172.10 million to 86.90 million. Four live rows cut that to
44.30 million. All five controllers read 38.06 million input words. Across
the clips, that saves 40.1–40.9% or 60.6–61.4% of operand reads. External
link traffic stays the same.

Each mesh achieves the same read count as its alternating counterpart by
keeping two column halves in local sums. Its pipeline takes another 8 or
10 clocks to drain per panel. An isolated position still needs both halves.
Short 32-term blocks give those extra clocks and the moving registers
little time to pay for themselves.

**The running sums matter.** Each extra row requires 42 B of integer sums
and 64 B of FP32 sums, excluding the small input queues and pipeline. The
local design adds 106 B for two rows or 318 B for four. If all extra FP32
sums spill to SRAM and accesses serialize, add 2.507 s or 3.760 s to the
example. That brings the 16-lane Conv INT4 case to 19.12 s, slower than
the original. The next integration test should measure how much of this
traffic can overlap scaling before paying for all the extra registers.

## Routed comparison

Each logic block was mapped to GF180MCU 7-track 3.3 V cells and routed
with clock trees and extracted wires. The area columns add the cell
footprints of separate MAC/controller and FP32 storage runs, excluding
tap cells, routing whitespace, the FP32 scaler itself, SRAM and other logic.
The slack values are the worst controller results across nine process/RC
combinations at 40 ns, including 250 ps uncertainty and ±5% timing derates.

| Controller | MAC, mm² | FP32 bank, mm² | Sum, mm² | Setup, ns | Hold, ns | OpenROAD findings on MAC |
|---|---:|---:|---:|---:|---:|---|
| One row | 0.165 | 0.086 | 0.251 | +7.882 | +0.253 | 1 antenna, 1 fanout |
| Alternate | 0.238 | 0.167 | 0.405 | +7.794 | +0.235 | Clear |
| Systolic 2×8 | 0.268 | 0.167 | 0.434 | +7.498 | +0.231 | 1 antenna |
| Alternate pairs | 0.441 | 0.335 | 0.777 | +5.734 | +0.170 | 1 antenna |
| Systolic 4×8 | 0.494 | 0.335 | 0.830 | +8.946 | +0.234 | 9 antenna, 1 slew |

Rounding is applied after summation. The first routing recipe missed
setup on both alternating designs (−0.577 and −6.313 ns) and hold on the
4×8 mesh (−0.427 ns). The table uses the tighter routing recipe for all
five, with local repairs on the two alternating controllers. The 16-lane
repair strengthened three drivers and added a diode. The wider repair
strengthened five drivers. An additional diode alone did not clear the
last antenna finding on the wide controller.

The two-row bank initially missed hold by 0.080 ns. Rebuilding the buffer
trees and permitting more hold buffers on the shared result inputs fixed
it. A local diode cleared the remaining antenna finding. The repaired
bank has +14.792 ns setup and +0.327 ns hold, independently of the MAC.
The one-row reference bank has one antenna finding. The four-row bank
has +14.105 ns setup and +0.327 ns hold after a local repair. That repair
removed the remaining slew failures and reduced antenna findings from
19 nets to one. Six drivers now see 10 loads against the stricter target
of nine. Both 32-lane controllers would use this bank.

All five controllers have zero detailed-route errors in OpenROAD. The
tool skips a LEF58 enclosure rule. These are block comparisons. Full-chip
timing across block boundaries, grid voltage and foundry checks remain
open.

## Power and the next board

Both speech columns use eight sampled groups of four rows, seven ternary
and one INT4, or 16,384 products per sample. They count the MAC, its own
control and SRAM activity. The peak column takes the larger speech value.
The final column is a separate 512-output synthetic comparison including
the FP32 register bank. It adds the energy of two independent replays of
the same sequence, including eight extra drain clocks for the bank.
All energy figures exclude scaler arithmetic.

| Controller | Conv, µJ | FFN, µJ | Speech peak, mA | Synthetic with bank, µJ |
|---|---:|---:|---:|---:|
| One row | 2.404 | 2.335 | 180 | 3.407 |
| Alternate | 1.976 | 1.879 | 188 | 2.993 |
| Systolic 2×8 | 2.524 | 2.437 | 193 | 3.552 |
| Alternate pairs | 1.874 | 1.771 | 262 | 2.919 |
| Systolic 4×8 | 2.418 | 2.338 | 265 | 3.473 |

On Conv INT4 the alternating 16-lane logic uses 0.051 µJ more than the
single-row control, but the SRAM saves 0.479 µJ. Both speech samples
save 18–20% overall at this boundary. The 2×8 mesh spends more on its
extra logic and registers than it saves on reads. The 32-lane alternating design
saves another 5–6% over 16 alternating lanes on these two samples. On the
synthetic comparison with the bank included, the additional saving is 2.5%.
For a single Bonsai position, the larger controller gets no time advantage
and uses more energy.

[Activity data](activity.csv) includes both SRAM profiles, single-position
and multi-position Bonsai, alternating signed extrema (`stress`) and the
synthetic mixed sequence (`scale`). Each CSV row excludes the separate
FP32 register bank. Timing derates are disabled in power analysis, with
a fixed 150 ps clock input transition across all layouts.

The estimates use routed, zero-delay gate activity at the typical 3.3 V
corner, extracted wire loads and propagated clock arrivals. The model
adds missing flip-flop internal energy from ngspice. It overlays sixteen
idle SRAM byte macros, replacing four on each read with the release's
3.31 V `bank1b3` read profile. Peak means the largest 1 ns average in
these traces over a ±0.75 ns SRAM clock offset sweep. The second
`bank3b1-highc` profile tests sensitivity. Gate glitches, package, the
distributed supply, voltage feedback and the remaining chip are outside
this comparison.

Keep the die load separate from the future motherboard. For example,
going from 16 alternating lanes to 32 raises mean current on the Conv
INT4 sample from 8.425 to 12.226 mA. At 25–100 mΩ of common DC resistance
that adds only 0.095–0.380 mV of average drop. The short pulse is a
different constraint. The two speech samples reach about 188 versus
262 mA at the cell rails. The extra 74 pC in that 1 ns window has to
come from nearby charge storage or the supply network. A board regulator
rating alone cannot predict the voltage minimum.

**Before adopting 32 lanes**, repeat the [integrated
comparison](../paired/README.md) at that width.
Recheck exact outputs and total clocks, then replay the same tiles on
the extracted full grid with the package model. Sweep the new board's
impedance, decoupling and rail tolerance at both clock edges against
the 3.0 V floor before choosing the wider design.
