# Choosing a tile size for Shohin

Compare the two projections of a 76-frame audio feed-forward layer using [Accord](../../accord/README.md#try-it). Run from the silicon repository root.

```sh
nix develop .#accord --command python3 -m verification.benchmarks.tiling.search \
  --shape 76 704 192 --shape 76 176 704
```

Each `--shape M N K` multiplies M input rows by N output channels across K features. Pass the padded K used on the wire (176 becomes 192 for K64 groups). The [search](search.py) tries the distinct K limits of 64, 128, 192 and 256 that fit the projection. The runtime chooses the row count and output width. The same deterministic dense inputs are used for every candidate. No model files are needed.

The search checks CPU and RTL results and command streams, then validates each trace in Lean before ranking. Run [the full suite](../../accord/README.md#try-it) separately when changing the hardware or contract. Results are ordered by endpoint cycles, breaking ties by fewer transferred bytes and then preferring the K128 baseline. Use `--overlap` for a separate simulation-only comparison. Wait-first remains the hardware recommendation.

| Projection | Wait-first K128 | Fastest wait-first | Total wire bytes before → after |
| --- | ---: | ---: | ---: |
| 76 × 704 × 192 | 50.15 ms | K192 · 40.68 ms | 561,587 → 339,526 |
| 76 × 176 × 704 | 39.85 ms | K256 · 35.76 ms | 383,035 → 538,546 |

K192 covers the full depth of the first projection. The runtime loads two panels into the weight banks, uses each input batch twice and reverses row order between pairs. For the second projection, K256 fits eight rows at a time, so the host reloads weights more often. The runtime uses K192 for that projection. It costs 1.34 ms extra and saves 61,350 bytes compared with K256.

The dense test uses unit scales, as in speech replay. The runtime skips a scale upload when the most recent write to that address matches every byte the tile needs. A smaller tile can reuse the beginning of a larger one. A shorter write makes the old tail unavailable for reuse. Each projection starts fresh.

Each shape gets a `results.csv` and per-candidate traces in `build/verification/accord/search/MxNxK/`. The byte totals count all request and response frames, including CRCs. The payload columns count padded weights, activations, scales and outputs separately. Times assume 25 MHz, an always-ready return path and statistics disabled. Each measurement starts after reset and INFO. Packing, host operations and FPGA delays are excluded.

## Choose a tile under a transfer budget

Suppose the second projection can transfer at most 500,000 bytes. K256 is
fastest but exceeds the budget. Use the CSV from the command above to find
the fastest wait-first schedule that fits, then tighten the limit.

```sh
python3 - <<'PYTHON'
import csv

with open("build/verification/accord/search/76x176x704/results.csv") as f:
    rows = [r for r in csv.DictReader(f) if r["mode"] == "seq"]
for budget in (500_000, 400_000, 300_000):
    # The CSV is already ranked within each mode.
    best = next((r for r in rows if int(r["wire_bytes"]) <= budget), None)
    if best is None:
        print(budget, "no feasible schedule")
    else:
        print(budget, best["tile_k"], best["cycles"], best["wire_bytes"])
PYTHON
```

At 500,000 bytes, K192 wins with 927,406 cycles and 477,196 wire bytes.
At 400,000, K128 wins with 996,338 cycles and 383,035 wire bytes.
Compare the `weights` and `activations` columns. K128 sends 92,928 fewer
weight bytes and the same number of activation bytes.

## When to use Sherry

Pass `--sherry` to the same command to compare Q2 and Sherry on **identical** 3:4 weights, activations and K64 scales. Each quartet must already have exactly one zero. The search never prunes a model. Both encodings must reproduce the same dense integer answer. A quartet occupies five bits in Sherry and eight in Q2. At 76 × 704 × 192 with K192 this cuts the weight payload from 33,792 to 21,120 bytes. This fixture varies weight scales, so it sends more scale bytes than the dense test. Total traffic falls from 358,156 to 345,484 bytes and time from 40.90 to 39.10 ms.

For a [single capture](../../accord/README.md#inspect-a-projection) append `sparse` (Q2) or `sherry` to the numeric arguments. `sherry32` separately exercises independently varying K32 scales, narrower panels and padded tails. Results from the paired search go under `search/MxNxK/sherry/`.

## Keep a hidden layer on Shohin

[The chain test](../../accord/host/chain.cpp) runs Sherry → SiLU → INT8 → Q2. The hidden layer has 64 channels. The first projection can write the new activations and scales into Bank 2. The host path reads FP32 outputs and sends those values back after applying the same conversion. A separate pass checks the hidden bytes and FP16 scales without charging the inspection reads to either timing. Both paths must agree on every final FP32 word.

After `make accord`, run `build/verification/accord/host/chain 6 32 192` for a 6-row, 32-output example with 192 inputs. The full sweep from `make accord-stress` writes `build/verification/accord/chain.csv` and covers K64 groups at K = 64, 128, 192 and 256, N = 32 or 64, and every M that fits the 2 KiB input region and 16-row limit.

[Chain.lean](../../accord/shohin/Chain.lean) checks the two command sequences and proves that the resident path saves `324 × M + 85` wire bytes. Six rows save 2,029 bytes and 197 endpoint cycles. Host conversion time is excluded. This experiment uses the chip’s approximate conversion on both paths. A wider, biased speech layer with host-side SiLU requires a separate comparison.
