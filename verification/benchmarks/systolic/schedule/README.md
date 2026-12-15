# Reducing voltage dips in the 32-lane pipeline

**Keep the current Guard schedule.** Among the scheduling options,
advancing the scaler clock helps writes most. A weight read still limits
readback. The [power delivery study](../delivery/README.md) compares
that shift with gating unused accumulator registers and changing fillers.

This study uses the [routed Guard design](../pipeline/physical.md), its
16 KiB scratchpad and the 25 MHz interface. We want the core to stay
between 3.030 and 3.600 V, with less than a 5% slowdown on every primary
workload. The lower target includes 30 mV of headroom above the 3.000 V
library limit. Neither a new clock tree nor a new board has been built.

## Which change helps?

The simulation uses separate core and I/O supplies. The nominal core
source is 3.446 V with a total ±0.5% allowance. Each row below uses a
200 ns burst with per-cycle logic activity, powered gate traces and
voltage feedback between the distributed core grid and the package.
The write column combines the low and high source runs. The read
column uses the low source with gold wires.

| Same layout and work | Q8 write range | Q8 readback minimum |
|---|---:|---:|
| Original clock | 3.0046–3.5955 V | 3.0163 V |
| Scaler 350 ps earlier | **3.0521–3.5922 V** | **3.0239 V** |

The [write runs](schedule-spice.csv) improve by 47.5 mV at the low
endpoint. Simply [holding the input bus still](quiet-bus.md) changes
that minimum by −0.15 mV. Current drawn by the scaler's clock and 1,678
registers coincides with the link's clock current. Separating those
pulses preserves their charge and the number of compute cycles.

The [readback minimum](return-spice.csv) occurs at 52 ns on a bank 0
weight read by the engine. The host reads bank 1 a clock later. The
first return data transition follows roughly 40 ns after the dip.
Deferring a host write cannot remove that weight read. At ±0.25% core
tolerance, the shifted case reaches 3.0315 V, only 1.5 mV above the
design goal. Budgeting around that small a margin would be premature.

The earlier clock is a sensitivity test. It shifts both edges of just
the scaler's clock and register currents. The remaining cells, data
delays and capacitance stay fixed. The [nine-corner timing estimate](fp-stagger.md)
leaves 119.5 ps of hold margin out of the scaler. The unchanged layout
has 78.7 ps of worst hold slack overall. Confirm actual skew, hold,
gating checks, electrical limits and supply after routing. Keep the
weight-read burst in that comparison. The present 47 Ω readback
fixture also shows about −0.35 V of receiver undershoot. Recheck
[termination](../pipeline/damping.md) with the future board.

## Would pausing host writes be simpler?

Penzai can fill the inactive weight bank while the accelerator runs.
The [endpoint replay](REPLAY.md) uses two speech variants and one
Bonsai block at 1, 8 and 16 positions. Times cover transfers and
projections. They exclude the rest of the models. All five policies
matched the reference outputs and moved the same bytes.

| When to pause writes | Speech slowdown | Largest Bonsai slowdown | Lowest Q8 write screen |
|---|---:|---:|---:|
| Guard, ordinary arbitration | — | — | 3.0134 V |
| Serial, all computation | 0.57–0.60% | 9.52% | 3.0364 V |
| Meta, fetching scales while scaling | 0.011–0.015% | 0.17% | 3.0189 V |
| Quiet, handoff pending or scaler busy | 0.15–0.16% | 2.26% | 3.0293 V |
| Early, start Quiet one clock sooner | 0.18–0.19% | 2.87% | 3.0361 V |

These are [reduced-model results](schedule-rails.csv), across four
supply and package combinations per selected burst. The screen compares
the original clock numbers and independently selects busy bursts on each
trace. For example, Quiet raises the original interval to 3.107 V but
moves the limiting event to the handoff. The scratchpad registers the grant
one clock before the physical write. Early prevents all eight handoff
collisions in this stress job. In ngspice, Quiet reaches 3.0134 V during the
handoff and 3.0259 V in the busy scaling window. Early still reaches
only 3.0257 V on that scaling window. Neither pause meets the goal.

## Evidence and reproduction

- [Penzai workloads and fault recovery](REPLAY.md)
- [Gate simulation, window selection and package feedback](POWER.md)
- [Clock offsets, timing paths and readback](fp-stagger.md)
- [Input bus isolation](quiet-bus.md)
