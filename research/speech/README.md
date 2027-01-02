# Comparing speech encoders

Each feed-forward block expands the encoder width to a hidden width
and projects back. The three designs below use **5,406,720 ternary
weights** each across 22 blocks. At 28 frames, the matrix products for
192 → 640 take **9% less time** than for 160 → 768 in RTL simulation.

![Simulated time for 22 expansion and contraction pairs. Width 192 with hidden width 640 takes 597.5 ms, 128 with 960 takes 641.4 ms, and 160 with 768 takes 657.0 ms.](../../docs/diagrams/architecture-search.svg)

The runtime pads ternary (`q2`) input widths to multiples of 64. The
160 → 768 and 192 → 640 expansions therefore both process 192 inputs per
frame. Producing 640 outputs instead of 768 saves 60.4 ms across 22
expansions. Projecting back takes 1.0 ms longer.

## Run the sweep

From the repository root, use the [research setup](../README.md). No weights
or recordings are needed. Each row of the CSV includes the inputs to the
experiment and the estimated totals.

```sh
python3 research/speech/explore.py > build/ffn-sweep.csv
python3 research/speech/explore.py --frames 14 --pairs 22 --format q2 \
    --shape 176 704 --shape 192 640
```

The [default sweep](explore.py) compares 20 candidates at 28 frames and
22 expansion/contraction pairs per clip. Among the three equal-weight
designs, 128 → 960 transfers the fewest bytes but takes 43.8 ms longer
than 192 → 640.

| Width → hidden → width | Weights | Tiles | Wire bytes | Cycles | At 25 MHz |
|---|---:|---:|---:|---:|---:|
| 176 → 704 → 176 | 5,451,776 | 1,518 | 7,020,112 | 15,864,200 | 634.568 ms |
| 192 → 640 → 192 | 5,406,720 | 1,452 | 7,291,328 | 14,938,374 | 597.535 ms |
| 128 → 960 → 128 | 5,406,720 | 1,320 | 7,132,444 | 16,033,776 | 641.351 ms |
| 160 → 768 → 160 | 5,406,720 | 1,584 | 7,315,462 | 16,424,540 | 656.982 ms |

## Change the experiment

```python
from research.speech.explore import sweep

shapes = [(width, 4 * width) for width in (128, 160, 176, 192)]
for row in sweep(shapes, frames=28, pairs=22, format="q2"):
    print(row["width"], row["ms_25mhz"], row["sent"], row["received"])
```

Count frames at the input to the block, after subsampling. For variable-length
audio, measure each distinct frame count and weight it by its frequency.
If the network changes width or length between layers, describe the individual
calls with [`measure`](../../docs/performance.md#measure-a-new-shape).

The script simulates each distinct matrix shape once and counts every call.
It uses generated data and unit scales, serializes transfers and excludes host
work. Different scale patterns, overlap and keeping results on chip can change
the cost. Check promising schedules on real inputs before choosing a model.

[Compare trained Conformer variants](conformer/README.md) · [Test a tensor](../README.md#with-a-pytorch-layer)
