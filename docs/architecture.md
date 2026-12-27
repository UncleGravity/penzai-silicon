# How Shohin computes a layer

A model can be much larger than Shohin’s 16 KiB of on-chip memory. The host keeps the model and sends a few rows and columns at a time. Each small multiplication is a **tile**. The host decides what to load, what to reuse and when to fetch a result.

![The host sends weights and inputs over a 32-bit link and receives results over an 8-bit link. Shohin computes tiles in local memory.](diagrams/architecture.svg)

- **The host runtime** schedules layers, packs numbers into bytes and handles operations such as attention and normalization.
- **The KR260 FPGA** translates host requests into transfers on the chip’s pins.
- **Shohin** multiplies tiles, applies scales and can prepare the next layer’s inputs.

## Where the 32 lanes go

A *lane* computes one dot product at a time. Shohin has two rows of 16 lanes. Each row gets its own inputs. The two rows see the same weights, so they can compute 32 outputs while fetching each weight just once from SRAM.

Suppose the host sends a tile with 16 output columns and 64 inputs per row. With ternary weights, each pass through the weights reads 64 words from the active weight bank.

| Input rows | First pass | Second pass | Weight words read from SRAM | Outputs |
| ---: | --- | --- | ---: | ---: |
| 1 | Row 0 | — | 64 | 16 |
| 2 | Rows 0 and 1 together | — | 64 | 32 |
| 3 | Rows 0 and 1 together | Row 2 alone | 128 | 48 |

In all three cases the host only needs to send the weights once. The engine handles more than 16 columns in panels. A panel with fewer than 16 columns or a job that applies ReLU or SiLU runs one row at a time. Both rows share a scaler, so pairing halves weight reads for a full pair without guaranteeing twice the speed.

## Follow one output

Run `python3 -m examples.matmul` or open the [interactive guide](viz/index.html) locally. The [example](../examples/matmul.py) multiplies **one row of 64 inputs by 16 columns of weights**. The result is a row of 16 numbers. Only the first row of lanes is active.

In the [command format](spec/fp32-block-matmul.md) this shape is `M=1, N=16, K=64`. The inputs are signed bytes. Each weight takes two bits and represents −1, 0 or +1. The word *ternary* refers to those three choices.

### 1. Put the tile in memory

Shohin has four 4 KiB memory banks. Each bank contains four 1 KiB SRAM blocks working together to store 32-bit words. Counting only the data being written, the host sends 356 bytes for this tile.

| Bank | Address | Purpose | Example |
| --- | --- | --- | ---: |
| 0 | `0x0000` | Packed weights for this tile | 256 B |
| 1 | `0x1000` | An alternative set of weights | Unused |
| 2 | `0x2000` | Inputs | 64 B |
| 2 | `0x2800` | One weight scale per output | 32 B |
| 2 | `0x2A00` | One input scale per block of 32 | 4 B |
| 3 | `0x3000` | Floating-point results written by the chip | 64 B |

The [die rendering](diagrams/shohin.webp) shows banks 2 and 3 across the top, 0 and 1 across the bottom. Logic and wires surround the banks. The gold squares along the edge connect to the carrier through bond wires.

### 2. Start the work

The host sends a 32-byte `RUN` descriptor selecting bank 0 and starting fresh sums. **A successful RUN means the job started. A successful WAIT means the results are ready.**

The engine uses banks 0, 2 and 3. The host can load the next tile’s weights into bank 1 while the engine runs. The two clients share an arbiter that grants one bank access each clock. The host waits before replacing inputs or scales in bank 2.

### 3. Compute the sixth number

Hardware counts from zero, so the sixth output comes from **lane 5**. All 16 active lanes see the same inputs. They differ in which weights they use. For every 32 inputs the integer lane computes a sum and the shared scaler restores its magnitude. This lets two parts of a layer use different numerical ranges.

| Inputs | Nonzero weights in lane 5 | Integer sum | Input scale | Weight scale | Contribution |
| --- | --- | ---: | ---: | ---: | ---: |
| First 32, all 2 | Six positive | 12 | 0.5 | 0.5 | +3 |
| Last 32, all 1 | Eight negative | −8 | 0.25 | 0.5 | −1 |

The answer is **3 − 1 = 2.0**. Both blocks share a weight scale. Shohin fetches scales in bursts and reuses them within a group. The scales use 16-bit floating point and the running sum uses 32 bits. For bit-exact results, use the [reference arithmetic](spec/fp32-block-matmul.md). Some steps truncate low bits.

The integer lanes also support binary weights, sparse ternary weights with exactly one zero per four values (Sherry 3:4), and 4-bit or 8-bit integers. Wider weights use additional shift-and-add steps. The shared scaler still performs multiplications.

### 4. Read, accumulate or reuse

For this tile, the host waits and reads 64 bytes from bank 3. There are two useful ways to avoid a round trip when running a larger network.

- **Continue a long dot product.** Keep the partial sums in bank 3, load the next part and run again with `FIRST=0`.
- **Feed another layer.** On the final part, Shohin can apply ReLU or an approximation of SiLU. For compatible shapes with 32 or 64 outputs it can turn the results into signed bytes and 16-bit scales in bank 2. The host supplies the next layer’s weights and weight scales.

## From commands to pins

The host sends 32 bits per transfer and receives eight. Each direction has a ready/valid handshake and CRC-32C error detection. The runtime polls the bridge for the reply to `WAIT`. The host can use polling without an interrupt wire.

[Follow a command through the RTL](../hardware/ip/accelerator/README.md) · [Physical link and reset](spec/physical-link.md) · [Timing and power](project-status.md)

To regenerate the false-color die view from the local layout, install the Python package `klayout` and the `cwebp` command, then run `python3 docs/viz/render_die.py /path/to/chip_top.gds.gz`. The renderer checks the [layout hash](../releases/gf180mcu/manifest.json) before drawing selected layers.
