# Compare architectures before training

Three candidates in the [example sweep](../examples/measure.py) have exactly
**5,406,720 feed-forward weights** each. In simulation, the 192 → 640 design
takes **9% less time** than 160 → 768 on the same 28 frames.

![Simulated times for 22 Q2 expansions and contractions over 28 frames. Width 192 with hidden width 640 takes 597.5 ms, 128 with 960 takes 641.4 ms, and 160 with 768 takes 657.0 ms.](diagrams/architecture-search.svg)

The difference comes from expansion. Shohin pads 160 inputs to 192 for Q2,
so both designs process 192 inputs per frame. The wider encoder expands
to 640 outputs instead of 768. Across 22 expansions it saves 60.4 ms and
spends 1.0 ms more on contractions.

## Reproduce the 20-candidate sweep

Run `nix develop .#core` and `make runtime`. Confirm `shohin info` lists `rtl`. From the repository root, run

```sh
python3 examples/measure.py > build/ffn-sweep.csv
```

The [example](../examples/measure.py) needs only the standard library and the
built simulator. Each candidate has 28 frames after subsampling, 11 layers and
two feed-forward blocks per layer. Each block expands the width, then contracts
it. The script simulates each distinct projection once. For the figure above,
multiply each direction’s RTL cycle count by 22 and divide by 25,000 for
milliseconds. The CSV sums both projections. Wire bytes include all bytes
sent and received.

| Width → hidden → width | FFN weights | Tiles | Wire bytes | Cycles | At 25 MHz |
|---|---:|---:|---:|---:|---:|
| 176 → 704 → 176 | 5,451,776 | 1,518 | 7,020,112 | 15,864,200 | 634.568 ms |
| 192 → 640 → 192 | 5,406,720 | 1,452 | 7,291,328 | 14,938,374 | 597.535 ms |
| 128 → 960 → 128 | 5,406,720 | 1,320 | 7,132,444 | 16,033,776 | 641.351 ms |
| 160 → 768 → 160 | 5,406,720 | 1,584 | 7,315,462 | 16,424,540 | 656.982 ms |

The first row is the baseline. Of the three equal-weight designs, 128 → 960
uses the fewest tiles and transfers the fewest bytes. It still takes 43.8 ms
longer than 192 → 640.

## Adapt the experiment

Keep model definitions, search rules and ranking in the research project.
Shohin measures one independent matrix multiplication at a time.

1. **Start with the baseline.** Trace representative input lengths through the
   model. For a linear layer taking `[B,T,K]` to `[B,T,N]`, use `M = B × T`
   only if the runtime actually flattens those rows together. Count each call
   separately when execution is per sequence. Record the number of calls.
2. **Identify what runs on Shohin.** Send only the supported projections to
   [batch matmul](cli.md#batch-measurements). Use logical dimensions and the
   intended weight format. Leave padding, tile selection and transfers to Shohin.
   Measure host operators separately. Reject invalid candidates such as widths
   incompatible with the head count before simulation.
3. **Reuse independent measurements.** Deduplicate identical `(M,N,K,format)`
   requests within one run. For persistent results also key by schema, backend,
   worker hash, device profile/revision and build inputs. Save the command and
   the Git revision. Recheck if scales, scheduling or hardware change.
   Fusion, overlap, or data kept resident between calls require an actual run
   of that sequence.
4. **Report the tradeoffs.** Sum cycles and both byte directions with their
   call counts. At 25 MHz divide cycles by 25,000 for milliseconds. Keep host
   costs and unknowns visible. A projection time under budget still leaves
   preprocessing, attention, convolutions and the classifier to account for.
5. **Validate before ranking.** For a compatible exported model, compare the
   baseline with `shohin run MODEL CLIP.wav --backend rtl --profile --json`.
   Check each shape, tile count, cycles and bytes. Resolve discrepancies before
   extrapolating. Test accuracy and false triggers on trained candidates.

Synthetic inputs cannot establish model quality, power, or physical link latency.
See [measurement boundaries](cli.md#interpreting-results) before reporting end-to-end numbers.
