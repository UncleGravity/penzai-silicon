# Shohin matrix accelerator

The host puts input rows, packed weights and scale factors in local memory. A `RUN` command describes the multiplication, or *tile*. Start with the [worked example](../../../docs/architecture.md) or the [command specification](../../../docs/spec/fp32-block-matmul.md).

## Follow a tile through the RTL

The [endpoint](platform/fp32_matmul_endpoint.sv) connects the host, engine and four memory banks. The [matrix engine](core/fp32_matmul_engine.sv) contains the job sequencer and three data stages.

| Stage | What to look for |
| --- | --- |
| Command | The [memory controller](core/fp32_memory_controller.sv) checks the CRC-32C checksum and the 32-byte descriptor. A successful `RUN` reply means the job has started. |
| Fetch | `operand_fetch` queues packed weights from bank 0 or 1 and inputs from bank 2. It reserves space for outstanding SRAM replies. |
| Compute | The [weight unpacker](core/fp32_weight_unpack.sv) decodes one panel of up to 16 columns. Two rows of integer lanes share the decoded weights. Each lane accumulates 32 terms into a 21-bit sum. |
| Scale | `scale_accumulate` passes the sums and FP16 scales to the [shared scaler](core/fp32_block_scaler.sv). Both rows keep FP32 running sums in registers while the integer lanes move to the next block. |
| Finish | The [epilogue](core/fp32_epilogue.sv) can apply ReLU or SiLU and turn results into signed bytes for another layer. The engine finishes its writes and waits for outstanding requests before reporting completion. |

A full 16-column panel with two available input rows and no fused activation uses all 32 lanes. A single remaining row, a short panel or a fused activation uses one row at a time. The host sees the same result layout in either case.

On the Shohin carrier, send `WAIT` and check for `DONE` before reading results or uploading the next weights. The engine permits uploads to the idle weight bank during compute, but [waiting improves the core voltage margin](../../../verification/electrical/power/README.md). The [platform guide](platform/README.md) explains memory ownership and the clock interface.

Run `make test-fp32` in the [core shell](../../../docs/workspace.md) to check the endpoint against the [numerical model](../../../verification/reference/fp32_matmul.py).
