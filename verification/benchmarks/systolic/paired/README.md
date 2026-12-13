# Two input rows on 16 lanes

**Continue with the streamed engine for a future revision.** It reuses
the FP32 registers, has the shortest speech time, and preserves single-position
performance. The cached engine needs less energy per test tile but has a
deeper voltage dip. Keep the hardened release unchanged.

| At 25 MHz | Release | Streamed | Cached |
|---|---:|---:|---:|
| Mean speech projection time saved | — | 21.82% | 19.77% |
| Total speech SRAM traffic saved | — | 11.84% | 35.06% |
| Mapped logic area | 0.760 mm² | 0.828 mm² | 0.891 mm² |
| Worst hold after local timing repairs | +54 ps | +18 ps | +5 ps |
| Core energy, Q2 tile, K256 | 38.7 µJ | 36.2 µJ | 34.2 µJ |
| Lowest core voltage, routed stress windows | 3.003 V | 2.997 V | 2.963 V |

Energy and voltage compare first routes with the hardened release.
[Timing and placement](physical/README.md) and [supply checks](power/README.md)
use actual routed gate activity or extracted wires. The voltage screen is
a reduced simulation calibrated against the release.

**Neither prototype is ready for fabrication.** The 3.000 V floor, antenna
and electrical checks are still open. On the streamed Q8 stress window,
a hypothetical 3.320 V minimum source recovers the core to 3.029 V.
Keep the high end bounded and validate the new board and nonlinear
package model after electrical repairs. Defer 32 lanes until that passes.

These are experimental versions of the [Shohin engine](../../../../hardware/ip/accelerator/core/fp32_matmul_engine.sv).
The [patch](paired.patch) applies to a scratch tree. It leaves the released RTL,
16 KiB SRAM, host protocol, external pins and board alone.

## What changes

Read a weight once and use it on two rows before advancing to the next weight.
There is one set of 16 adders and two sets of 16 integer sums. Skip zero
activations, share the weight scales and send each row through the existing
FP32 scaler. The two implementations differ in where they keep the FP32 sums.

| Variant | During scaling | Tradeoff |
|---|---|---|
| Streamed | Write the first row to Bank 3. Read the second row while feeding the scaler. Swap row order for the next 32 terms. | Reuses the 16 existing FP32 registers. Extra SRAM activity coincides with scaling. |
| Cached | Keep both rows in registers between groups. Use Bank 3 only for the initial values and final outputs. | Adds 16 FP32 registers (64 bytes). No tags or replacement policy. |

In streamed mode, the first three clocks can prefetch up to three old sums.
Their replies replace sums already consumed. Missed grants shorten this prefix.
A three-clock tag distinguishes read data from write acknowledgments.
Stalled writes pause the scaler. A FIRST tile starts with zero sums.

Only complete 16-column panels with two available rows and no fused activation
use the new schedule. Odd last rows, narrower panels and fused ReLU or SiLU
use the original schedule. Requantization still follows the output stage.

## Results from full endpoint replay

At 25 MHz, all three designs returned identical FP32 projections through
the V3 interface. Each variant matched 147,202,048 speech outputs against
CPU and captures, plus 537,600 Bonsai outputs against CPU. These are times
for offloaded projections including transfers, commands and readback.
They exclude the rest of each graph and host preparation.

| Workload | Release | Streamed | Cached |
|---|---:|---:|---:|
| Mean speech projection time, 9 clips × 2 models | 21.713 s | 16.953 s | 17.402 s |
| Mean time saved per run | — | 21.82% | 19.77% |
| Conv INT4, 4 s clip | 18.686 s | 14.615 s | 15.002 s |
| FFN INT4, same clip | 18.677 s | 14.568 s | 14.949 s |
| Bonsai, 1 position | 0.489 s | 0.489 s | 0.489 s |
| Bonsai, 8 positions | 3.105 s | 2.450 s | 2.564 s |
| Bonsai, 16 positions | 6.093 s | 4.781 s | 5.039 s |

The 4 s clip is LibriSpeech 2902-9006-0006. The text cases cover the
seven projections in block 3 of Bonsai 2 2B. A single position took
exactly 12,230,151 clocks in every design. Across speech runs, streamed
saved 21.31–22.18% and cached saved 19.30–20.11%.

| Speech totals, millions of 32-bit accesses | Release | Streamed | Cached |
|---|---:|---:|---:|
| Weight reads | 3,602 | 1,813 | 1,813 |
| Engine FP32 partial and result traffic | 390 | 1,706 | 390 |
| All scratchpad accesses, including host | 5,667 | 4,996 | 3,680 |

Both designs eliminated 49.7% of weight reads. FPGA link traffic was identical.
The [earlier controller estimate](../controllers/RESULTS.md) held other stages
constant. On the full endpoint, streaming saved 2.142 billion clocks overall.
The MAC phase accounts for 1.611 billion, fetching weight scales once per
pair saves another 273 million, and separate FP32 load/store phases shrink
by 230 million. Scaling itself takes 22 million more clocks.

Caching takes 2.65% longer in aggregate but avoids 1.316 billion Bank 3
accesses. Across the two SRAM current profiles that saves an estimated
1.14–1.20 J over all 18 runs compared with streaming. This is SRAM energy
only. The extra registers, clock tree and longer schedule also consume energy.

## Reproduce

From the silicon checkout, use the normal development shell and the PDK named
by the Makefile. Each output directory must be new. Staging copies tracked
sources from the working tree and checks the resulting engine hash.
No model weights or physical build are needed for the SRAM stress test.

```sh
trial=verification/benchmarks/systolic/paired
out=$(mktemp -d)
export PDK_ROOT="$PWD/artifacts/pdk-18519922"
for variant in streamed cached; do
    python3 "$trial/stage.py" "$variant" "$out/$variant"
    python3 "$trial/stress.py" "$out/$variant" --out "$out/$variant-stress"
    make -C "$out/$variant" test-phase-gates formal
done
(cd "$out/streamed" && sby -f --prefix build/stream proof/stream.sby)
ENGINE="$out/streamed/hardware/ip/accelerator/core/fp32_matmul_engine.sv"
```

Each variant runs 252 SRAM tests. They compare all 4,096 words after each
of 246 successful jobs and check six non-finite inputs for fault status.
The streamed tests also interrupt scaling in three places. The endpoint
suite checks the protocol and results with and without clock gating.

The [stream proof](proof/stream.sv) starts at a clean paired scaling
boundary. It allows arbitrary grant stalls and requires a reply three clocks
after every accepted access. It proves slot reuse, scaler lane ordering and
that the pair drains before exit. It assumes the active scaler clock and
abstracts arithmetic faults. The separate Bank 2 proof checks clock exclusion
for Bank 2 reads. Bank 3 accesses deliberately overlap the scaler.

The [Penzai replay](replay/README.md) requires the captured workloads.
To summarize the [recorded runs](results.csv) without weights or a PDK, run

```sh
python3 verification/benchmarks/systolic/paired/replay/compare.py \
    verification/benchmarks/systolic/paired/results.csv
```

For a physical run, continue with the [layout instructions](physical/README.md)
and [power instructions](power/README.md).
