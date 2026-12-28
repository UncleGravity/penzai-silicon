# Shohin

Shohin is a **32-lane neural network accelerator** with **16 KiB of on-chip
memory**. It handles matrices much larger than that by working on a few rows
and columns at a time.

The [chip design](hardware/targets/gf180-asic/README.md), [carrier board](hardware/boards/shohin/README.md),
[FPGA bridge](hardware/targets/kr260-host/README.md) and [inference engine](docs/cli.md)
are all in this repository. You can [run a classifier](#try-it) on
simulated Shohin with just a laptop.

**Submitted for fabrication** on GlobalFoundries’ 180 nm process (GF180MCU).
The design [passed timing analysis at 25 MHz](docs/project-status.md).
Silicon measurements are pending.

[![Shohin’s die layout. Four teal memory banks sit inside a ring of gold bond pads.](docs/diagrams/shohin.webp)](releases/gf180mcu/README.md)

*Shohin’s layout in false color, 3.932 × 2.531 mm. Each teal bank holds
4 KiB. Look for the seal in the upper left.*

## How it works

The full model stays in memory on an AMD Kria KR260. Its Arm CPU splits
large matrix multiplications into pieces called **tiles**. The FPGA sends
each tile to Shohin and brings the results back.

![The KR260 sends tiles over a 32-bit link. Shohin’s four memory banks feed 32 lanes and a shared scaler. Results return over an 8-bit link.](docs/diagrams/architecture.svg)

Each lane computes a [dot product](docs/architecture.md#follow-one-output).
A **ternary weight** tells it to add the input (+1), subtract it (−1) or
skip it (0). With both rows active, one memory read gives 16 weights to
32 lanes.

![One word holds 16 ternary weights. The two rows apply the same signs to different inputs. A weight of −1 contributes −2 in row A and −5 in row B when the inputs are 2 and 5.](docs/diagrams/row-pairing.svg)

For a [tile with 64 inputs and 16 columns](docs/architecture.md#where-the-32-lanes-go),
one row produces 16 outputs. Two rows produce **32 outputs from the same
64 weight reads**. Both share the hardware that scales and sums the results.

## Designing models for Shohin

These two speech encoder designs each have **5,406,720 ternary weights**
in their feed-forward layers. The first fits into fewer tiles and takes
**9% fewer cycles**.

| Layer shape | Tiles | Simulated time |
| --- | ---: | ---: |
| 192 → 640 → 192 | 1,452 | 598 ms |
| 160 → 768 → 160 | 1,584 | 657 ms |

The simulation assumes 25 MHz and covers only the feed-forward projections
in 11 encoder blocks over 28 frames. [Compare 20 shapes](docs/architecture-search.md)
before training a model.

## Try it

With [Nix and flakes](docs/workspace.md), run a classifier that distinguishes
high and low tones. The [example](examples/tone.py) generates the model and
audio locally. Shohin’s simulated logic runs both matrix multiplications.

```sh
nix develop .#accord
make runtime
uv run --locked --extra export examples/tone.py build/tone
shohin run build/tone build/tone/high.wav --backend rtl --capture build/high
accord check build/high --rtl
```

Expect **`high`**. [Accord](verification/accord/README.md) replays both
multiplications and checks the decision against the original model.

[Architecture](docs/architecture.md) · [Development](docs/workspace.md) · [Verification](verification/README.md) · [First power-up](docs/project-status.md#first-power-up) · [Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
