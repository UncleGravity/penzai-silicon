# Shohin V2 pipeline

The [banked accumulator](../delivery/banked/README.md) keeps the Guard
schedule and clocks up to four accumulator words at a time. See the routed
comparison for the supply, layout and fallback results.

**Guard is the reference 32-lane pipeline.** It uses a single SRAM read
per clock and a dedicated snapshot clock gate. It cuts the average time for the offloaded
speech projections by 26% and avoids 1.316 billion SRAM accesses across
18 runs. It gives the 961 registers that hand results to the scaler
their own clock enable. The same pipeline without this gate is `fast`.

The fastest schedule, `fast2`, saves 35% by reading weights and
activations together. Its [supply simulation](power.md) reaches 2.956 V.
All three pass [25 MHz timing](physical.md), but none has comfortable
supply margin. The 16-lane V2 default and the hardened release are
unchanged.

At 3.446 V nominal with a total ±0.5% source allowance, two detailed
Q8 write tests on `guard` span **3.0046–3.5955 V**. This leaves about
4.5 mV of headroom. The [scheduling study](../schedule/README.md) compares pausing host
writes with an earlier scaler clock and identifies a separate readback limit.

## How a tile runs

```text
 B0 or B1  weights ─┐
                    ├─► 4-word queues ─► shared decoder ─► 2 × 16 lanes
 B2  activations ───┘                                          │
                                                               ▼
 B2  scales ───────────────────────────────────────────► K32 snapshot
                                                               │
 B3  load/store ◄────► two local rows ◄────► shared FP32 scaler ◄─┘
                             │
                      optional epilogue
```

The [RTL](../../../../hardware/ip/accelerator/pipeline/) has three data
stages. A tile sequencer handles metadata, row and panel boundaries,
faults, and activation or requantization.

1. **Fetch** reserves queue space on each read grant. A consumed weight can
   free a slot on the same clock as a new request. The host can fill the
   inactive weight bank, subject to arbitration.
2. **Compute** shares one decoded weight across two input rows. The 32
   integer sums stay stable until the scaler accepts the group. Single
   rows, narrow tails and fused activations use the first row only.
3. **Scale** takes a snapshot of 32 signed 21-bit sums, their scales and
   row controls. It consumes one update per clock while the next group
   computes. The two 16-word FP32 rows stay local between groups. An
   additional handoff waits if the scaler is busy. Each tile still
   reads or writes its final results through bank 3.

The snapshot holds 84 bytes of integer dots plus scale values and
control. The extra FP32 row costs 64 bytes of registers. Both fit without
changing the 16 KiB scratchpad or the [wire format](../../../../docs/spec/fp32-block-matmul.md).
Up to two banks read in one cycle, giving a peak 200 MB/s internally
at 25 MHz. All writes and host accesses stay exclusive.

## What changed performance

The two speech columns cover 160 offloaded projections from the same
four-second recording. Bonsai covers seven projections from block 3.
All times are seconds at 25 MHz including the simulated link. Full model
latency also includes host preparation, other operations and decoding.

| Schedule | Change | Conv INT4 | FFN INT4 | Bonsai 1 | Bonsai 8 | Bonsai 16 | Logic mm² |
|---|---|---:|---:|---:|---:|---:|---:|
| sync | 32-lane reference | 13.171 | 13.165 | 0.489 | 2.188 | 4.231 | 0.8631 |
| split | Separate stages, same schedule | 13.171 | 13.165 | 0.489 | 2.188 | 4.231 | 0.8593 |
| stream | Start row B before row A drains | 12.772 | 12.767 | 0.489 | 2.126 | 4.102 | 0.8599 |
| early | Stream + prefetch | 12.757 | 12.750 | 0.467 | 2.132 | 4.115 | 0.8587 |
| wide | Early + paired reads | 11.844 | 11.837 | 0.450 | 1.961 | 3.790 | 0.8590 |
| buffer | Early + compute/scale overlap | 11.702 | 11.698 | 0.440 | 2.000 | 3.850 | 0.9425 |
| dual | Buffer + paired reads | 10.389 | 10.381 | 0.412 | 1.771 | 3.401 | 0.9419 |
| cache | Buffer + local second row | 9.889 | 9.885 | 0.440 | 1.746 | 3.359 | 1.0079 |
| cache2 | Cache + paired reads | 9.042 | 9.036 | 0.412 | 1.585 | 3.054 | 1.0073 |
| fast | Cache + immediate FIFO credit reuse¹ | 9.738 | 9.739 | 0.435 | 1.739 | 3.344 | 1.0069 |
| fast2 | Fast + paired reads | 8.529 | 8.531 | 0.400 | 1.527 | 2.931 | 1.0080 |
| guard | Fast + dedicated snapshot clock | 9.738 | 9.739 | 0.435 | 1.739 | 3.344 | 1.0073 |

¹ The snapshot also moves onto the metadata clock to avoid clocking it throughout scaling.

Logic area is from full-chip synthesis, excluding SRAM and pads.
The stages use compile-time choices so unused alternatives disappear
during synthesis. [Area and register counts](mapped.csv) and
[cycle and traffic counters](primary.csv) give the raw measurements.

On Conv INT4 the extra local row cuts bank 3 compute accesses from 81.29
million to 18.62 million. Total SRAM accesses fall from 238.91 million
to 176.24 million. Link traffic stays at 86,626,559 bytes. The scaler
accepts 76.12 million updates over 92.94 million active clocks (81.9%).
83.2% of its active clocks overlap other work. Its remaining wait at
the controller drops from 4.42 s to 0.72 s. Writing both rows at tile
boundaries raises explicit load/store time from 0.45 s to 0.92 s.

Across [nine recordings](extended.csv) per speech model, mean projection
time falls from 15.280 s to 11.297 s on fast and 9.892 s on fast2.
Both pipelines cut SRAM accesses from 4.996 billion to 3.680 billion
across the same 18 runs. **All 1,316,044,800 avoided accesses are on
bank 3**, where intermediate sums used to go. The host still moves
1,801,644,750 bytes. Parallel reads save another 1.405 s per run by
changing when the SRAM accesses occur. The dedicated clock gate in
guard preserves every measured clock count and output from fast.

| Across 18 speech runs | sync | fast | fast2 |
|---|---:|---:|---:|
| Average SRAM throughput at 25 MHz, MB/s | 72.7 | 72.4 | 82.7 |
| Clocks with at least one SRAM grant | 72.7% | 72.4% | 68.0% |
| Clocks spent waiting for scaling | 33.6% | 7.4% | 8.5% |
| Clocks issuing a MAC update | 26.1% | 35.3% | 40.3% |

Percentages use the sum of endpoint clocks. SRAM grants can overlap
other work. The 200 MB/s figure is the peak during a paired read.
The synchronous baseline and all three candidates matched 147,202,048
speech and 537,600
Bonsai output values. The tests check execution of the same quantized
models. They do not measure speech recognition quality.

## A single tile

These are engine clocks for 8 × 32 outputs with K=128, per-32 scaling
and resident operands, from the same [wire tests](verification.md).
RUN through WAIT adds 35 clocks. The table excludes data transfer.

| Weight format | sync / split | fast | fast2 |
|---|---:|---:|---:|
| Q1 | 3577 | 2681 | 2441 |
| Sherry34 | 3737 | 2649 | 2441 |
| Q2 | 3833 | 2865 | 2441 |
| Q4 | 5177 | 3889 | 3369 |
| Q8 | 7769 | 5969 | 5417 |

The three smallest formats finish in the same time on fast2. Reducing
the number of weight words further leaves the same number of lane and
scale updates.

## Reproduce

* [Functional tests and formal proofs](verification.md)
* [Speech and Bonsai replay](REPLAY.md)
* [Layout and timing](physical.md)
* [Energy, voltage and board assumptions](power.md)
