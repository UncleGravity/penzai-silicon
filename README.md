# Shohin

Shohin is a **32-lane neural network accelerator** with **16 KiB of on-chip
memory**. It works on a few rows and columns at a time so it can process
matrices much larger than its memory.

The [chip design](hardware/targets/gf180-asic/README.md), [carrier board](hardware/boards/shohin/README.md),
[FPGA bridge](hardware/targets/kr260-host/README.md) and [inference engine](docs/cli.md)
are all in this repository. You can [run a classifier](#try-it) on
simulated Shohin with just a laptop.

**Submitted for fabrication** on GlobalFoundries’ 180 nm process (GF180MCU).
The design [passed timing analysis at 25 MHz](docs/project-status.md).
Silicon measurements are pending.

[![A wireframe KR260 connects to Shohin’s 100 × 100 mm carrier board. A gold line links the chip-on-board module to an enlarged view of the 3.932 × 2.531 mm die.](docs/diagrams/carrier-and-die.webp)](releases/gf180mcu/README.md)

*Four Pmod headers and a ribbon cable connect the KR260 to Shohin’s carrier.
Each teal region in the enlarged [die layout](docs/diagrams/shohin.webp) holds 4 KiB.*

## How it works

The full model stays in memory on an AMD Kria KR260. Its Arm CPU splits
large matrix multiplications into pieces called **tiles**. The FPGA sends
each tile to Shohin and brings the results back.

![The FPGA sends 32-bit words to Shohin. Four SRAM banks feed two rows of 16 lanes and a shared scaler. Results return one byte at a time.](docs/diagrams/architecture.svg)

Each lane multiplies its row’s input by its column’s weight. A ternary
weight of **+1** keeps the input, **−1** flips its sign and **0** contributes
nothing to the [sum](docs/architecture.md#follow-one-output).

![Rows A and B share 16 weights. In the first column, 2 × (+1) = 2 and 5 × (+1) = 5. The next two columns show multiplication by −1 and 0.](docs/diagrams/row-pairing.svg)

All 16 columns work in parallel. Both rows share the same weights, so one
memory read feeds 32 lanes. For a [tile with 64 inputs per row](docs/architecture.md#where-the-32-lanes-go),
two rows produce **32 outputs from the same 64 weight reads** as one row.

## Designing models for Shohin

These two speech encoder designs each have **5,406,720 ternary weights**
in their feed-forward layers. The first expands to fewer columns and takes
**9% fewer cycles**.

| Layer shape | Tiles | Simulated time |
| --- | ---: | ---: |
| 192 → 640 → 192 | 1,452 | 598 ms |
| 160 → 768 → 160 | 1,584 | 657 ms |

These times cover the feed-forward projections in 11 encoder blocks over
28 frames at 25 MHz. [Compare 20 shapes](docs/architecture-search.md) or
[try your own layers](docs/performance.md) before training.

## Try it

With [Nix and flakes](docs/workspace.md), run a classifier that distinguishes
high and low tones. The [example](examples/tone.py) generates the model and
audio locally. Shohin’s simulated logic runs both matrix multiplications.

```sh
nix develop .#accord
make runtime
demo=$(mktemp -d build/demo.XXXXXX)
uv run --locked --extra export examples/tone.py "$demo/model"
shohin run "$demo/model" "$demo/model/high.wav" --backend rtl --capture "$demo/run"
accord check "$demo/run" --rtl
```

Expect **`high`**. [Accord](verification/accord/README.md) replays
[both multiplications](docs/inference.md) and checks the decision against the original model.

[Architecture](docs/architecture.md) · [Development](docs/workspace.md) · [Verification](verification/README.md) · [First power-up](docs/project-status.md#first-power-up) · [Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
