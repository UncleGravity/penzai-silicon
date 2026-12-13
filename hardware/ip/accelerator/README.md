# Shohin matrix accelerator

Shohin multiplies a small piece of a matrix at a time. The host puts inputs,
packed weights and scale factors in local memory, then sends a `RUN` command
describing that piece, or *tile*. The same SystemVerilog design runs on the
[GF180 chip](../../targets/gf180-asic/README.md) and the
[ECP5 prototype](../../targets/ecp5-accelerator/README.md).

To see the arithmetic, run `python3 -m model.example` from the repository root.
The [example](../../../model/example.py) uses 64 input values and 16 columns
of ternary weights. Each of the 16 lanes computes one output.

The experimental [32-lane pipeline](../../../verification/benchmarks/systolic/pipeline/README.md)
separates operand fetch, integer computation and FP32 scaling. It has
its own build and verification flow. The default design follows below.

## Two rows on 16 lanes

V2 reads one set of weights for two input rows. The same 16 lanes take
turns updating two sets of 21-bit integer sums. The scaler keeps one row
of FP32 partial sums in registers and streams the other through Bank 3.
Rows exchange roles between 32-input blocks. This saves weight reads
without adding another SRAM or changing the host command.

Pairing needs two rows, a full 16-column panel and no fused activation.
An odd last row, partial panel, ReLU or SiLU uses the single-row schedule.
See the [measured tradeoffs](../../../verification/benchmarks/systolic/paired/README.md).

## Follow a RUN command

Start at the [endpoint](platform/fp32_matmul_endpoint.sv), which connects the
host, engine and four memory banks. The [command specification](../../../docs/spec/fp32-block-matmul.md)
calls the tile layout **Profile 2, Rev 3**. **V3** is the version of the
wire protocol carrying those commands.

| Step | Source | What happens |
| --- | --- | --- |
| Accept | [Memory controller](core/fp32_memory_controller.sv) | Check the CRC-32C checksum and the 32-byte job description. A successful `RUN` reply means the job has started. |
| Schedule | [Matrix engine](core/fp32_matmul_engine.sv) | Fetch inputs and scales, reuse scales within a group and schedule up to 16 columns at once. |
| Compute | [Weight unpacker](core/fp32_weight_unpack.sv) | Decode one of five weight formats into shift and sign controls. Each lane computes an integer dot product over 32 inputs. For ternary weights it adds, skips or subtracts the input. |
| Scale | [Block scaler](core/fp32_block_scaler.sv) | Multiply each dot product by the input and weight scales (16-bit floats). Add it to the running sum (32-bit float). |
| Finish | [Epilogue](core/fp32_epilogue.sv) | Optionally apply ReLU or SiLU and convert results to 8-bit inputs for the next layer. The engine writes the results and waits for outstanding memory requests to complete. |

The host sends **`WAIT` to check completion** before reading the results.
While the engine works, the host can fill the other weight bank.
The [platform guide](platform/README.md) shows how they share memory.

Run `make test-fp32` in the [core shell](../../../docs/workspace.md) to check
the endpoint against the [independent numerical model](../../../model/fp32_matmul.py).
