# Compare architectures before training

Three speech encoder designs in the [sweep](../examples/measure.py) have
**5,406,720 feed-forward weights** each. In RTL simulation, 192 → 640 takes
**9% less time** than 160 → 768 for these projections on 28 frames after
subsampling.

![Simulated times for 22 Q2 expansions and contractions over 28 frames. Width 192 with hidden width 640 takes 597.5 ms, 128 with 960 takes 641.4 ms, and 160 with 768 takes 657.0 ms.](diagrams/architecture-search.svg)

Shohin pads 160 inputs to 192 for Q2, so both expansions process 192 inputs
per frame. The wider encoder only needs 640 outputs. Across 22 expansions
it saves 60.4 ms and spends 1.0 ms more on contractions.

## Reproduce the 20-candidate sweep

From the repository root, run `nix develop .#core` and `make runtime`.
The core shell sets `PYTHONPATH` for the local package. Outside Nix, with
the RTL workers built, replace `python3` with `uv run --locked python`.

```sh
python3 examples/measure.py > build/ffn-sweep.csv
```

The CSV sums expansion and contraction across 11 layers with two feed-forward
blocks each. This prints each shape followed by its expansion and contraction
times in milliseconds at 25 MHz, in chart order.

```sh
python3 - <<'PY'
from examples.measure import PAIRS, projections
from shohin import measure

for shape in [(192, 640), (128, 960), (160, 768)]:
    rows = measure(projections(*shape))
    print(shape, [round(r.device_ms_at_25mhz * PAIRS, 1) for r in rows])
PY
```

The first row below is the baseline. Wire bytes are `sent + received`.

| Width → hidden → width | FFN weights | Tiles | Wire bytes | Cycles | At 25 MHz |
|---|---:|---:|---:|---:|---:|
| 176 → 704 → 176 | 5,451,776 | 1,518 | 7,020,112 | 15,864,200 | 634.568 ms |
| 192 → 640 → 192 | 5,406,720 | 1,452 | 7,291,328 | 14,938,374 | 597.535 ms |
| 128 → 960 → 128 | 5,406,720 | 1,320 | 7,132,444 | 16,033,776 | 641.351 ms |
| 160 → 768 → 160 | 5,406,720 | 1,584 | 7,315,462 | 16,424,540 | 656.982 ms |

Of the three equal-weight designs, 128 → 960 uses the fewest tiles and
transfers the fewest bytes. It still takes 43.8 ms longer than 192 → 640.

## Adapt the experiment

1. **Trace the baseline.** Use representative input lengths after subsampling.
   For a layer taking `[B,T,K]` to `[B,T,N]`, use `M = B × T` if the runtime
   flattens the batch. For per-sequence execution, count B calls with `M = T`.
2. **Choose valid widths.** In a copy of the script, set `FRAMES`, `PAIRS`
   and `CANDIDATES`. Filter by head count and weight budget before simulation.
   Each candidate uses `2 * PAIRS * width * hidden` feed-forward weights.
3. **Measure independent projections.** The script [simulates each shape once](performance.md#measure-a-new-shape)
   and counts every call toward cycles and bytes. Measure host work separately.
   For overlapping transfers or data kept on chip, measure the full sequence.
4. **Validate the estimate.** For a compatible model, compare each shape,
   tile count, cycle count and byte total with
   `shohin run MODEL CLIP.wav --backend rtl --profile --json`.
   Check [accuracy and false triggers](cli.md#run-a-classifier) on trained candidates.
