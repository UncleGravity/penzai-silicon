# How Shohin computes a layer

A model can be much larger than Shohin’s **16 KiB of SRAM**. The KR260 keeps the model in DRAM. Its Arm CPU splits large matrix multiplications into *tiles*. The FPGA transfers each tile to Shohin and brings back the results. The host also handles operations such as attention and normalization.

## Follow one output

With Python 3.10 or later, run `python3 -m examples.matmul` from the repository root, or open the [interactive guide](viz/index.html) locally. The [example](../examples/matmul.py) multiplies **one row of 64 signed bytes by 16 columns of ternary weights**. The [command format](spec/fp32-block-matmul.md) calls this shape `M=1, N=16, K=64`.

The sixth number in the output is **2.0**. Follow it from the memory banks to lane 5, counting from zero.

### 1. Put the tile in memory

Each teal region on the [die](diagrams/shohin.webp) holds 4 KiB. The numbers beside the banks show how much space this tile uses. The chip’s logic and wiring surround the banks. The gold pads at the edge connect to the module through bond wires.

![Die layout. The top banks hold 100 bytes of inputs and scales in bank 2 and 64 bytes of results in bank 3. Below them, bank 0 holds 256 bytes of weights and bank 1 is free.](diagrams/memory.webp)

The host writes **356 bytes** of data in four `WRITE` commands. Each command also needs a header, checksums and replies.

| Bank | Byte address | Contents | Payload |
| ---: | --- | --- | ---: |
| 0 | `0x0000` | 64 words of 16 two-bit weights | 256 B |
| 1 | `0x1000` | Available for the next tile’s weights | — |
| 2 | `0x2000` | 64 signed inputs | 64 B |
| 2 | `0x2800` | One weight scale per output | 32 B |
| 2 | `0x2A00` | One input scale per 32 inputs | 4 B |
| 3 | `0x3000` | 16 floating-point results written by Shohin | 64 B |

The host then sends a 32-byte `RUN` descriptor selecting bank 0 and starting fresh sums. The engine owns banks 0, 2 and 3 until it finishes. The hardware allows concurrent writes to bank 1, with one bank grant per clock. On the [Shohin carrier](../hardware/boards/shohin/host.md#link-timing), wait for the tile to finish before uploading the next weights to preserve power margin.

### 2. Unpack one word

Four [SRAM blocks](../hardware/ip/accelerator/platform/matmul_scratchpad.sv) in a bank read the same word index. Each contributes one byte. The sixth word starts at byte address `5 × 4 = 0x0014`.

![Four SRAM blocks return bytes 55, A9, AA and AA in hexadecimal. Lane 5 takes the second pair of bits in A9. The code 10 represents +1.](diagrams/weight-word.svg)

The drawing follows increasing lane numbers, starting with the **least significant pair** in each byte. In [Q2](spec/fp32-block-matmul.md#4-weight-packing-and-arithmetic-lanes), `00` means −1, `01` means zero and `10` means +1. The decoder also accepts `11` as zero.

Lane 5 takes bits 11 and 10 of the word. Its weight is **+1**, so the sixth input, **2**, adds **2** to that lane’s sum.

### 3. Scale the two sums

Each lane accumulates 32 integer products at a time. Lane 5 keeps six twos in the first block and subtracts eight ones in the second. The other weights are zero. The red marks show which terms contribute.

![For lane 5, six twos give 12 and eight negated ones give −8. The shared scaler multiplies 12 by 0.5 and 0.5 to get 3, then −8 by 0.25 and 0.5 to get −1. The sum is 2.0.](diagrams/scaling.svg)

The input scale changes from 0.5 to 0.25 halfway through the row. The weight scale stays at 0.5 for all 64 inputs. This turns the two sums, 12 and −8, into **3 − 1 = 2.0**.

Shohin fetches the 16-bit scales in bursts, reuses them within each group and accumulates the scaled contributions in 32-bit floating point. Some steps truncate low bits. The [arithmetic specification](spec/fp32-block-matmul.md) defines the exact result.

### 4. Read, accumulate or reuse

**`RUN → DONE` means the job started.** Check that `WAIT` returns `DONE` for this job before using its results. Here the host reads 64 bytes from bank 3. The sixth float is at `0x3014`, five 4-byte steps after `0x3000`.

Two cases let the host skip a round trip.

- **Continue a dot product.** Keep the partial sums in bank 3, load the next part and run again with `FIRST=0`. Keep the output order and split at weight scale group boundaries.
- **Feed another layer.** On the final part, Shohin can apply ReLU or an approximation of SiLU. For 32 or 64 outputs it can write signed bytes and 16-bit input scales to bank 2. A compatible next layer can use these directly once the host supplies its weights and weight scales.

## Where the 32 lanes go

The example uses one row of 16 lanes. Give Shohin a second input row and the same weight read can feed **both rows**. Imagine the second row’s sixth input is 5. In column 5, one +1 weight contributes 2 to the first sum and 5 to the second.

![Logical cutaway of two rows of sixteen lanes. One decoded weight per column feeds both rows. Column 5 multiplies the same +1 by different inputs.](diagrams/paired-rows.svg)

For 64 inputs and 16 ternary output columns, each pass reads 64 weight words from SRAM. The host sends the weights once in all three cases.

| Input rows | First pass | Second pass | Weight words read | Outputs |
| ---: | --- | --- | ---: | ---: |
| 1 | Row 0 | — | 64 | 16 |
| 2 | Rows 0 and 1 together | — | 64 | 32 |
| 3 | Rows 0 and 1 together | Row 2 alone | 128 | 48 |

The engine handles wider layers in panels of 16 columns. A short panel or a job with a fused activation uses one row at a time. Pairing halves weight reads for a full pair. Both rows still share a scaler, so the speedup depends on the [shape of the layer](../research/speech/README.md).

The lanes also support binary weights, sparse ternary weights with exactly one zero per four values (Sherry 3:4), and 4-bit or 8-bit integers. Wider integers take additional shift-and-add steps.

## From commands to pins

The FPGA sends four bytes per forward transfer. Shohin returns one byte per reverse transfer. Each direction has its own `VALID` and `READY` signals. Both must be high on a rising clock edge for a transfer to count.

![Four rising edges at 25 MHz. The chip takes word 4, stalls with READY low, then takes word 5 and word 6. Word 5 stays stable during the stall.](diagrams/handshake.svg)

This example shows the logical bus. The [FPGA bridge](../hardware/targets/kr260-host/README.md) staggers the physical byte launches, but all four belong to the same capture edge. The sender holds the word through a stall. CRC-32C protects the frames. The host polls for completion without an interrupt wire.

[Follow a command through the RTL](../hardware/ip/accelerator/README.md) · [Physical link and reset](spec/physical-link.md) · [Timing and power](project-status.md) · [Follow a classifier](inference.md)
