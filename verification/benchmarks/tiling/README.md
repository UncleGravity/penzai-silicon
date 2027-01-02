# Choosing a tile size for Shohin

A larger tile can reduce computation time while increasing data transfers.
For a 76-frame feed-forward layer, try two projections with generated inputs.
No model or recordings are required.

```sh
nix develop .#accord --command python3 -m verification.benchmarks.tiling.search \
  --shape 76 704 192 --shape 76 176 704
```

Each `--shape M N K` gives rows, output channels and **padded** input width.
With one scale per 64 weights, 176 inputs occupy 192 slots. The [search](search.py) tries
tile depths of 64, 128, 192 and 256 up to the padded width. The runtime chooses
the remaining tile dimensions. The tables use K128 to mean 128 inputs per
tile. Each candidate for a given shape uses the same inputs.
[Accord](../../accord/README.md) compares CPU and RTL results and command
streams, then checks each schedule in Lean.

| M × N × K | Time at K128 | Fastest tile | Wire bytes at K128 → fastest |
| --- | ---: | ---: | ---: |
| 76 × 704 × 192 | 50.15 ms | K192 · 40.68 ms | 561,587 → 339,526 |
| 76 × 176 × 704 | 39.85 ms | K256 · 35.76 ms | 383,035 → 538,546 |

K192 covers the full depth of the first projection, letting the runtime use
each input batch twice. In the second projection K256 fits only eight rows
at a time, so the host reloads weights more often.

Each measurement starts after reset and INFO, with statistics off and an
always-ready return path. Times assume 25 MHz and exclude packing, host work
and FPGA delays. The host waits for each tile to finish before uploading the
next. Add `--overlap` to measure overlapping writes separately in simulation.

## Choose a tile under a transfer budget

Read `build/verification/accord/search/MxNxK/results.csv` for each shape.
Rows rank by cycles, then total wire bytes including framing and CRCs,
then preference for K128. Separate columns count each type of payload.

For the second projection, the best tile depends on the transfer limit.

| Budget | Fastest tile that fits | Cycles | Wire bytes |
| ---: | ---: | ---: | ---: |
| 500,000 | K192 | 927,406 | 477,196 |
| 400,000 | K128 | 996,338 | 383,035 |
| 300,000 | None | — | — |

Compare the `weights` and `activations` columns. K128 sends 92,928 fewer weight
bytes than K192 and the same number of activation bytes. The runtime chooses
K192 for this projection. It costs an extra 1.34 ms and saves 61,350 bytes
compared with K256.

## When to use Sherry

Add `--sherry` to compare Q2 and Sherry on the same generated 3:4 weights,
activations and K64 scales. Each quartet has exactly one zero, so the two
encodings must reproduce the same integer answer. Sherry uses five bits per
quartet and Q2 uses eight.

For 76 × 704 × 192 with K192, weight traffic falls from 33,792 to 21,120 bytes,
total traffic from 358,156 to 345,484 bytes and time from 40.90 to 39.10 ms.
This test varies scales. The dense test uses unit scales, so the runtime
can skip more repeated scale uploads. Results go in the shape’s `sherry/` directory.

## Keep a hidden layer on Shohin

The [chain test](../../accord/host/chain.cpp) runs Sherry → SiLU → INT8 → Q2.
One path writes the 64 hidden channels and scales directly into Bank 2.
The other reads the FP32 outputs and uploads the same conversion from the
host. A separate pass verifies hidden bytes and scales without charging
inspection reads to either timing. Both paths must agree on every output bit.

After `make accord` in the Accord shell, run
`build/verification/accord/host/chain 6 32 192` for six rows, 32 outputs and
192 inputs. [Chain.lean](../../accord/shohin/Chain.lean) checks both schedules
and proves that keeping the hidden layer on chip saves `324 × M + 85` wire
bytes. Six rows save 2,029 bytes and 197 endpoint cycles. Host conversion
time is excluded. Both paths use the chip’s approximate conversion.

`make accord-stress` writes the full sweep to `build/verification/accord/chain.csv`.
It covers K64 groups at K = 64, 128, 192 and 256, N = 32 or 64 and each M
that fits the 2 KiB input region and the 16-row limit.
