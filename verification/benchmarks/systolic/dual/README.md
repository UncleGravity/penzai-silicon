# Two rows on 32 lanes

**Use the synchronous design for the next board study.** For
the modeled package, target **3.350 V ±0.5% total** ahead of the
inductor, including ripple and load regulation. At the tighter high
endpoint a deliberately aligned return burst leaves only 13 mV on the
I/O supply. Validate that budget with the actual converter and board.

The 16-lane
[streamed design](../paired/README.md) remains the V2 default. These
prototypes use the same die, pins, 25 MHz clock, commands, 16 KiB SRAM,
weight decoder and shared FP32 scaler. All variants have two sets of
partial sums. The difference is how they update those sums.

| Design | Row A | Row B | Extra state vs. streamed |
|---|---|---|---:|
| Streamed, 16 lanes | First cycle | Reuse the adders in another cycle | — |
| Synchronous, 32 lanes | Rising edge | Separate adders on the same edge | 0 bits |
| Staggered, 32 lanes | Rising edge | Capture operands, then commit on the falling edge | 77 bits |

The second bank runs only on paired work. A single row, an odd tail and
operations that require the single-row path keep their existing schedule.
The 40 ns period has a 23 ns high phase and a 17 ns low phase.

## What the extra arithmetic buys

[Endpoint replay](REPLAY.md) reduced mean speech projection time from
16.953 s to 15.280 s across two models and nine clips. Both 32-lane
versions gave the same bit-exact results, cycle counts and link traffic.
Bonsai's eight-position projection workload saved 10.7%. One position
gained nothing. The shared SRAM port, scaler and link still consume most
of the time. These are projected times for the offloaded operations.

| Routed full chip | Streamed | Synchronous | Staggered |
|---|---:|---:|---:|
| Logic area, mm² | 0.9724 | 1.0258 | 1.0190 |
| Worst setup, ns | 7.456 | 6.550 | 5.712 |
| Worst hold, ps | 81.8 | 85.3 | 78.6 |
| Clock-gating hold, ns | 1.232 | 1.214 | 0.743 |
| 2-bit tile, µs / µJ | 368.44 / 36.88 | 330.24 / 33.91 | 330.24 / 33.05 |
| 4-bit tile, µs / µJ | 527.16 / 53.94 | 438.16 / 47.36 | 438.16 / 45.58 |
| 4-bit tile average, mW | 102.3 | 108.1 | 104.0 |

[Energy](energy.csv) includes logic, clock and SRAM over RUN through WAIT
for 8×32 outputs, K=256, with a concurrent 4 KiB host write. The table
uses the larger nominal estimate across the SRAM mappings. I/O and the
rest of the system are excluded. Higher average power still uses less
energy because work finishes sooner. Logic area excludes SRAM, pads,
fillers and taps. The die dimensions stay fixed.

[Both 32-lane routes](repair.md) pass nine timing corners, the 5 pF pin
fixture, gated-clock checks and OpenROAD routing, antenna, connectivity
and internal electrical checks. The 32-lane builds stop at the engineering
stream. Neither has full manufacturing signoff.

## Power delivery

The initial [board study](../paired/power/envelope.md) tests a 3.36 V regulator
with ±0.5% accuracy and ±10 mV of additional disturbance. That gives
3.3332–3.3868 V ahead of the inductor. The feed model has 8 µF effective
capacitance before the switch, 45 mΩ and 1 nH in its path and 47 nF
effective after it. Socket, CoB bypass and package remain in circuit.
The short bypass mainly limits overshoot. Source accuracy supplies most
of the low-side headroom. A real switch must tolerate or control reverse
current. The converter, its protection settings and the layout still need
validation together.

[Matched screens](rails.csv) compare four five-cycle windows with the
same selection rule per layout. These include a stalled write with active
MACs, five dense writes with scaling, and read-heavy 2-bit and 4-bit MAC
windows. Each has four SRAM current and timing choices. For the Q8 writes
we also align the 32 data launches at index 2. The table takes separate
minima in the two clock phases. Each layout uses its own
captured activity. Placement differences can move the worst point.

| Core minimum in volts | Streamed | Synchronous | Staggered |
|---|---:|---:|---:|
| 3.285 V stress feed, routed | 3.000 | 3.008 | 2.972 |
| Proposed low source, rising phase | 3.064 | 3.055 | 3.017 |
| Proposed low source, falling phase | 3.040 | 3.049 | 3.045 |

The rounded 3.000 entry is **2.999807 V**. The design goal for these
experiments is 30 mV above the 3.000 V core floor, preferably 50 mV.
A smaller [six-wire core screen](energy.csv) at 3.294495 V is recorded
separately. It uses the busiest toggle window, which on the 32-lane chips
includes [return traffic](return-window.md). A write-only replay rejects
that traffic. The return study checks it with separate driver models.

### Checking both ends of the supply range

[Full write replays](nonlinear.csv) solve the nonlinear pad models,
package, board and distributed core grid together. Logic and SRAM
currents are prescribed. The guarded tests include hot metal resistance
(1.28×), 10% extra core activity current and source-dependent charge.
We replayed measured currents at 1.25 ps to check the solution and
estimate the periodic floor. The maximum difference in core extrema
between the independent replay and the transient was 0.176 mV.
See the [model assumptions](../paired/power/nonlinear.md).

| Measured from the simulations | Streamed | Synchronous | Staggered |
|---|---:|---:|---:|
| Mean core current during paired Q8 burst | 46.20 mA | 47.84 mA | 45.42 mA |
| Repeated compute with stalled writes, low source | 3.042 V | 3.052 V | 3.040 V |
| Repeated dense writes, low source | 3.043 V | 3.047 V | 3.040 V |
| Peak I/O during dense writes, high source | 3.559 V | 3.559 V | 3.559 V |
| Largest 85 °C current screen fraction | 69.9% | 53.4% | 53.9% |

[Current screens](current.csv) use the mean absolute current over
200 ns on VDD and VSS. They check drawn M1 sections, a conservative
single-finger cell tap estimate, upper metal and vias against the
unidirectional limits. The hottest features were checked against the
engineering GDS. These windows do not establish lifetime or sustained
temperature limits.

The [separate return study](return-window.md) found a 3.639 V I/O
peak on the synchronous route when six output crossings were forced
together. The 3.38680 V high endpoint therefore misses the 3.630 V
screen. With 3.36675 V at the same upstream node the peak fell to
3.617 V. The 3.33320 V test already covers the proposed 3.33325 V
low endpoint. This is a **total** error budget without another 10 mV
allowance. Normal per-bit timing estimates gave much lower peaks.

The staggered implementation saves another 2.5–3.8% energy over
synchronous on the test tiles, but its readback screen leaves just
13 mV of core headroom. Its lowest point is at an SRAM terminal.
These are independently placed routes, so the comparison selects an
implementation without isolating clock phase as the cause.

## Reproduce

Use the [route instructions](repair.md) in a fresh directory for each
variant. The following commands use the variables defined there. They
operate on the staged source and keep the checkout's engine intact.

```sh
make -C "$scratch/src" test-stream test-fp32 formal-bank2-phase formal-stream
python3 "$scratch/src/verification/sim/test_phase_reset.py"
patch -s -F 0 -d "$scratch/src" -p0 < "$dual/paired-reset.patch"
python3 "$scratch/src/verification/sim/test_phase_reset.py"
```

Use the gated endpoint target above. Running the standalone endpoint
script without its gate flag makes Verilator flag the synchronous
`pair_active` enable as unused. The routed configuration consumes it.

Each engine passed 252 streaming jobs, 1,007,616 checked words,
19,718 stalled writes, three aborts, 51,397 endpoint response bytes
plus live statistics and the stream and bank-phase proofs. The ordinary
reset test covers 15 states at two phases. Its activation mode bypasses
pairing. The second test explicitly interrupts active paired work at five
states on both sides of the gate sampling edge. Recovery includes an odd
tail. Powered RTL tested one, two, four and eight chips. Powered routed
simulations tested one and two chips. Equivalence compares each build to
its own RTL through synthesis and physical repair. Cross-design behavior
is checked by the endpoint and [model replays](REPLAY.md).

Use the [power prerequisites](../paired/power/nonlinear.md) including
the local release calibration inputs. Set `POWER_BUILD`, `POWER_LAYOUT`
and an empty `POWER_OUT` separately for each implementation. Metal checks
read `$POWER_LAYOUT/../backend-final/final/gds/chip_top.gds`. For a compact
16-lane checkpoint, use a scratch directory with a `candidate` symlink
and put a link to `qualification/physical/chip_top.gds` under that same
scratch directory at the expected GDS path. Set `POWER_LAYOUT` to the
symlink and retain the original `POWER_BUILD`.

```sh
bash "$dual/power.sh" capture
bash "$dual/power.sh" screen
bash "$dual/power.sh" feedback
```

For the 32-lane layouts also run the optional
[return checks](return-window.md#reproduction) after the high-source deck
exists. Use the original capture paths or regenerate the authenticated
inputs when moving a build.

With `ref`, `sync` and `phased` pointing to the three power output
directories, regenerate the measurements in a separate folder.

```sh
out=$(mktemp -d)
python3 "$dual/compare.py" --streamed "$ref" --sync "$sync" --phased "$phased" --out "$out"
python3 "$dual/summarize32.py" "$out" --streamed "$ref" --sync "$sync" --phased "$phased"
```
