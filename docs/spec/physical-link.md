# Shohin pin timing and reset

The [Rev 3 command and numerical specification](fp32-block-matmul.md) defines framing, CRC-32C, allowed transfers and errors. The [host guide](../../hardware/targets/kr260-host/README.md) identifies the compatible polling image. This document describes the transfer at the package pins.

## Module front end

One forward transfer carries a 32-bit word, one return transfer carries a byte. A transfer occurs on a rising link clock edge with both READY and VALID asserted for that direction. Hold the payload stable across stalls. The [front end](../../hardware/ip/accelerator/platform/link_frontend.sv) has a two-word ingress queue. Each pin feeds one input register. The second register holds a stalled word. Closing ingress accounts for the last registered READY grant.

The bridge can queue words before the chip accepts them. Verify the chip's CRC-protected `ACCEPT` before sending a `WRITE` or `RUN` payload. A successful `RUN` acknowledges launch. Check [completion](fp32-block-matmul.md#completion) with `WAIT` or `STATS` before using results. Reset invalidates partial frames and outstanding jobs.

## Clock schedule

The Penzai bridge uses a 100 MHz source. The 25 MHz link has a 40 ns period, 23 ns high and 17 ns low. The receive phase is +7.5 ns. The bridge applies its phase setting automatically. A host sample must represent the transfer at the corresponding package edge. A coincident FPGA clock edge alone cannot establish setup or hold.

## Reset and startup

Keep the socket disarmed until power, FPGA configuration and clock are qualified. Verify R80 is absent. On this board J21.11 is a quiet low output, and completion uses polling. The on-die IRQ driver still exists. See the [physical bring-up procedure](../../hardware/boards/bringup.md) before applying power.

After the enable guard, the bridge supplies four reset clocks and four settle clocks before traffic. A controlled warm reset waits for a complete final pulse, then asserts reset one 100 MHz cycle later. Loss of enable clears the pins independently. Power-good and software alone cannot catch every short rail fault.

The ASIC drives READY, VALID, IRQ and the dedicated return byte during powered reset. The reset mask forces the byte to zero, including during a controlled clock stop. The physical isolation buffers disconnect the host. This guarantee assumes powered, valid supplies. The ASIC does not provide fail-safe isolation during power collapse. Never tie outputs directly together.

## Timing evidence

Run extracted timing on the selected layout, then combine the board channels with the matching Vivado implementation. Review startup separately from steady transfers. An internal timing pass alone cannot qualify the carrier. See [current evidence](../project-status.md).

## Connecting multiple chips

Every matrix chip must support independent V3 transactions and continue an
accepted RUN while the host services another chip. One FPGA can assign each
chip a set of output columns, upload its operands and read back its results.
Each chip owns its scratchpad and one outstanding command. A future carrier
supplies target selection outside the packages. This topology uses the
existing single-chip pin map and the same V3 frames for each slot.

| Signal group | Array carrier connection |
|---|---|
| Clock and reset | Deliver a continuous link clock to every participating target, including during deselection and RUN. Coordinated reset clears every targeted transaction and the host bridge. |
| `h2c_data[31:0]` | Distribute the data to all slots or drive buffered branches. Only the enabled target may accept it. |
| `h2c_valid`, `c2h_ready` | Gate **both** strobes per slot with a registered, mutually exclusive selection. Set both low on every deselected slot. This prevents stray commands and premature response consumption. |
| `h2c_ready`, `c2h_valid`, `c2h_data[7:0]` | Route separate chip outputs into a mux or separately enabled external buffers. Return only the selected target's signals. Force ready/valid inactive when no target is selected. |
| `irq` | Mux the selected IRQ or sample each chip separately. Each push-pull output needs a distinct input or isolating buffer. Pending work can also be serviced by polling selected targets. |

The reserved SPI chip-select input leaves the return drivers active. In the full
development shell, `make sim-array` tests an ideal selector with 2, 4 and 8
powered RTL targets. A physical array still needs branch, turnaround, skew and
power qualification on its own carrier.
