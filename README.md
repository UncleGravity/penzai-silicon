# Shohin

Shohin is a **32-lane neural network accelerator** designed for the GF180MCU 180 nm process. It runs matrix multiplications with low-bit weights and 16 KiB of on-chip memory.

The lanes work in two rows of 16. Both rows can use the same weights at once, so one read from memory does twice the work. With ternary weights, each lane only has to add, subtract or skip an input. A shared floating-point unit scales the integer sums.

[![Shohin die layout with four teal memory banks surrounded by copper-colored routing and gold bond pads](docs/diagrams/shohin.webp)](docs/architecture.md)

*Selected layers of the [manufacturing layout](releases/gf180mcu/README.md) in false color. The die measures 3.932 × 2.531 mm. Look for the Shohin seal in the top left.*

## Try one multiplication

From the repository root, run this with Python 3.10 or newer. It needs only the standard library.

```sh
python3 -m examples.matmul
```

The [example](examples/matmul.py) prints the memory writes and commands for a single input row, then 16 results. The first six should be `-0.5  0.0  0.5  1.0  1.5  2.0`.

**Why is the sixth value 2.0?** [Follow the calculation](docs/architecture.md) or open [the interactive guide](docs/viz/index.html) in a local browser. Select a memory bank on the die, inspect each output and see the bytes that cross the link. The guide runs offline.

## Run a model

This repository contains the host runtime, the KR260 bridge, the chip and its carrier board. You can run the same matrix operations on a CPU or on the simulated chip. Start with a small classifier that distinguishes two tones.

```sh
nix develop .#accord
make runtime
uv run --locked --extra export examples/tone.py build/tone
shohin run build/tone build/tone/high.wav --backend rtl --capture build/high
accord check build/high --rtl
```

Expect `high`. [Accord](verification/accord/README.md) checks the decision against the original graph and replays the recorded projections on the RTL. No board or private model is needed.

## Where Shohin fits

The host keeps the model in memory and splits large matrix multiplications into tiles. The KR260 FPGA sends tiles to Shohin and returns the results.

![The host schedules tiles. The KR260 moves them to and from Shohin, where two rows of 16 lanes share weights and a scaler.](docs/diagrams/architecture.svg)

**Hardware status.** The P4 layout meets 25 MHz in simulation. Silicon measurements are pending. Use the [five-pair carrier](hardware/boards/shohin/README.md), four write groups and [controlled startup](docs/project-status.md). Start at 12.5 MHz. The three-pair carrier has a different power pinout.

## Explore the project

| Goal | Start here |
| --- | --- |
| Understand the chip | [Architecture](docs/architecture.md) · [SystemVerilog source map](hardware/ip/accelerator/README.md) |
| Write a driver | [Commands and arithmetic](docs/spec/fp32-block-matmul.md) · [Pins and reset](docs/spec/physical-link.md) |
| Run tests and simulations | [Development setup](docs/workspace.md) · [Verification](verification/README.md) |
| Run inference or compare model shapes | [CLI and Python](docs/cli.md) · [Architecture search](docs/architecture-search.md) |
| Check inference on Shohin | [Accord](verification/accord/README.md) · [Tile selection](verification/benchmarks/tiling/README.md) · [Bonsai replay](verification/benchmarks/bonsai/README.md) |
| Estimate an audio workload | [Speech encoder cost model](verification/benchmarks/audio_intent/README.md#estimate-the-encoder-cost) |
| Explore the hardware | [ASIC](hardware/targets/gf180-asic/README.md) · [KR260 bridge](hardware/targets/kr260-host/README.md) |
| Review the evidence | [Engineering limits](docs/project-status.md) · [Layout record](releases/gf180mcu/README.md) · [First-silicon tests](verification/silicon/README.md) |

To check the digital design against the model, including the multiplication above, run the portable suite with Nix and flakes enabled.

```sh
nix develop .#core --command make test
```

[Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
