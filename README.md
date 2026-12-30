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

One 176 × 704 ternary matrix takes 30.25 KiB. The KR260 stores the model in
DRAM. Its Arm CPU divides the work into tiles that fit in Shohin’s SRAM.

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

A layer with fewer weights can take more cycles if it leaves lanes idle.
You can [measure a layer](docs/performance.md), [check PyTorch tensors](examples/torch_projection.py)
and [verify a recorded inference](verification/accord/README.md) without a board.

![A 176-to-704 projection becomes packed weights, a tile schedule and RTL waveforms. Accord checks tensors and transfers. Accuracy, traffic, latency and power inform the next design.](docs/diagrams/codesign.svg)

### Speech classification

In a [comparison of two ternary encoders](research/speech/conformer/README.md),
FastConformer reduced the median simulated time for 44 matrix products from
**1.40 s to 0.72 s**. It correctly classified **252 of 336** synthetic
commands, compared with **298** for Conformer.

The timing covers Shohin's work and transfers. We measured classification
quality separately on the CPU. The [shape sweep](research/speech/README.md)
runs without the private weights and recordings.

### Accord

Accord compares recorded activations, integer sums and execution schedules
with the model and chip specifications. It can replay the matrix products on RTL.

In a separate [Conformer test](verification/accord/README.md#check-a-feed-forward-block),
Accord checks whether two operations can safely reuse a buffer. It also
rejects a plan that skips a bias addition. The bias is zero, so comparing
outputs alone would miss the error.

## Quickstart

With [Nix and flakes](docs/workspace.md), compare 20 encoder shapes and
five weight formats in simulation.

```sh
nix develop .#accord
make runtime
python3 research/speech/explore.py
python3 examples/quantization.py
```

[Try your own model](research/README.md) · [Follow a WAV through Shohin](docs/inference.md) · [Verify inference](verification/accord/README.md)

[Architecture](docs/architecture.md) · [Development](docs/workspace.md) · [First power-up](docs/project-status.md#first-power-up) · [Contributing](CONTRIBUTING.md) · [Credits](AUTHORS.md) · [Apache 2.0](LICENSE)
