# Shohin

Shohin is a 32-lane matrix multiplication accelerator for low-bit neural
networks. It has 16 KiB of SRAM and targets the GlobalFoundries 180 nm process.

It supports binary, ternary, sparse ternary (Sherry 3:4), INT4 and INT8
weights with INT8 activations, FP16 block scales and FP32 accumulation.

We use [RTL simulation](research/README.md) to compare layer shapes and
weight formats before training. Our [speech experiments](research/speech/README.md)
measure how those choices affect latency, data movement and classification accuracy.

This repository includes the [ASIC](hardware/targets/gf180-asic/README.md),
[carrier board](hardware/boards/shohin/README.md),
[KR260 FPGA bridge](hardware/targets/kr260-host/README.md),
[inference engine](docs/cli.md) and [verification tools](verification/README.md).

[Submitted for fabrication](releases/gf180mcu/README.md).
[Passed timing analysis at 25 MHz](docs/project-status.md). Awaiting silicon.

[![The AMD Kria KR260 connects to a 100 × 100 mm carrier. The enlarged Shohin die measures 3.932 × 2.531 mm.](docs/diagrams/carrier-and-die.webp)](hardware/boards/shohin/README.md)

## Architecture

Shohin can process layers much larger than its 16 KiB of SRAM. The KR260
holds the full model in memory and streams weights and activations to
Shohin in small tiles.

![The FPGA sends 32 bits at a time. Four SRAM banks supply 32 lanes in two rows of 16. Results return eight bits at a time.](docs/diagrams/architecture.svg)

[Two rows of 16 lanes](docs/diagrams/row-pairing.svg) can share one weight
read. Each lane computes integer products with shifts and additions.
INT4 and INT8 use [radix-4 Booth recoding](docs/spec/fp32-block-matmul.md#radix-4-modified-booth-decomposition)
to reuse the same lanes.

| Weights | Bits per weight | Steps per term |
| --- | ---: | ---: |
| Binary | 1 | 1 |
| Ternary | 2 | 1 |
| Sherry 3:4 | 1.25 | 1 |
| INT4 | 4 | Up to 2 |
| INT8 | 8 | Up to 4 |

Shohin can fuse ReLU or an approximation of SiLU and
[requantize outputs](docs/architecture.md#4-read-accumulate-or-reuse)
to INT8 for on-chip reuse.

## Codesign

Before training a model, you can [try different layer shapes in Python](docs/performance.md).
The simulator runs the same logic we submitted for fabrication and reports
how many clock cycles each shape takes and how much data moves between
the FPGA and Shohin.

![A 176-to-704 projection becomes packed weights, a tile schedule and RTL waveforms. Accord checks tensors and transfers. Accuracy, traffic, latency and power inform the next design.](docs/diagrams/codesign.svg)

We simulated 20 designs for a speech encoder’s feed-forward layers. Two had
the same number of weights, but one needed **9% fewer cycles** for the
matrix multiplications.

[Explore architectures](research/speech/README.md) · [Try your own model](research/README.md)

### Accord

Accord compares recorded activations, integer sums and execution schedules
with the model and chip specifications. It can replay the matrix products on RTL.

In a separate [Conformer test](verification/accord/README.md#check-a-feed-forward-block),
Accord checks whether two operations can safely reuse a buffer. It also
rejects a plan that skips a bias addition. The bias is zero, so comparing
outputs alone would miss the error.

## Quickstart

With [Nix and flakes](docs/workspace.md), compare 20 encoder shapes and
five weight formats in simulation. No trained weights or board required.

```sh
nix develop .#accord
make runtime
python3 research/speech/explore.py
python3 examples/quantization.py
```

[Check PyTorch tensors](examples/torch_projection.py) · [Follow a WAV through Shohin](docs/inference.md) · [Verify inference](verification/accord/README.md)

[Architecture](docs/architecture.md) · [Development](docs/workspace.md) · [First power-up](docs/project-status.md#first-power-up) · [Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
