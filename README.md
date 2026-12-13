# Shohin

Shohin is a small chip for running neural networks with low-bit weights. It takes one piece of a matrix multiplication at a time, computes 16 outputs in parallel and combines the results on chip. The whole working memory is **16 KiB**.

The idea is simple. When a weight is −1, 0 or +1, a circuit can subtract, skip or add an input. Shohin shares a floating-point scaler across 16 of these integer lanes. The same lanes also handle binary, sparse ternary, 4-bit and 8-bit weights.

[![Shohin chip layout with four teal memory banks surrounded by copper routing and gold bond pads](docs/diagrams/shohin.webp)](docs/architecture.md)

*Shohin V1 (Mask 05) on GF180MCU, a 180 nm process. This is a false-color rendering of the 3.932 × 2.531 mm layout. The four teal groups are SRAM. The lettering at the top left is part of the metal.*

**Shohin V2** reuses each panel of weights across two input rows on the same 16 lanes. This branch builds the [streamed engine](hardware/ip/accelerator/README.md#two-rows-on-16-lanes). It keeps the memory layout, commands and pinout compatible with V1. The [routed V2 design](verification/benchmarks/systolic/paired/physical/CLOSURE.md) meets 25 MHz across nine timing corners.

The die image and interactive walkthrough show **V1**. The [release record](docs/project-status.md) describes its 25 MHz checks. Silicon measurements are pending.

## Run one multiplication

From the repository root, with Python 3.10 or newer, run

```sh
python3 -m model.example
```

The [reference model](model/example.py) needs only the standard library. It prints the memory writes, the command and all 16 results. The first six should be `-0.5  0.0  0.5  1.0  1.5  2.0`.

**Why is the sixth value 2.0?** [Follow that output](docs/architecture.md) here on GitHub, or open [`docs/viz/index.html`](docs/viz/index.html) in a browser from your local checkout. You can select a memory bank on the die and trace any of the 16 outputs. The guide works offline.

## Where Shohin fits

[Penzai](https://github.com/UncleGravity/penzai) is the software runtime. It keeps the model in host memory, divides large layers into small multiplications called tiles and sends them through a Kria KR260 FPGA. The motherboard accepts either the chip or an ECP5 FPGA running the same accelerator logic.

![Penzai schedules tiles. The KR260 moves them to and from Shohin, which stores, computes and scales the results.](docs/diagrams/architecture.svg)

## Explore the project

| Goal | Start here |
| --- | --- |
| Understand the hardware | [Architecture walkthrough](docs/architecture.md) · [SystemVerilog source map](hardware/ip/accelerator/README.md) |
| Write a driver | [Commands and arithmetic](docs/spec/fp32-block-matmul.md) · [Pin timing and reset](docs/spec/physical-link.md) |
| Run simulations | [Development setup](docs/workspace.md) · [Verification](verification/README.md) · [Circuit and board studies](verification/electrical/README.md) |
| Estimate an audio workload | [Speech encoder cost model](verification/benchmarks/audio_intent/README.md#estimate-the-encoder-cost) · Runs with Python alone |
| Build hardware | [ASIC](hardware/targets/gf180-asic/README.md) · [KR260 host](hardware/targets/kr260-host/README.md) · [ECP5 module](hardware/targets/ecp5-accelerator/README.md) · [KiCad boards](hardware/boards/README.md) |
| Review the evidence | [Engineering limits](docs/project-status.md) · [Layout records](releases/README.md) · [First-silicon test](verification/silicon/README.md) |

To check the digital design against the model, including the multiplication above, use Nix with flakes enabled. This suite runs without a board, a foundry kit or a Penzai checkout.

```sh
nix develop .#core --command make test check-silu check-docs
```

**Before connecting hardware**, follow the [bring-up procedure](hardware/boards/bringup.md). The polling FPGA image drives a ribbon pin low. Fitting R80 can connect two outputs together.

[Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
