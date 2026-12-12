# KR260 host

The KR260 runs the host side of the [Shohin link](../../../docs/spec/physical-link.md).
The FPGA sends 32-bit words to the accelerator and receives one byte at a time.
Use the **Penzai bridge** for software control or the **standalone exerciser**
for a fixed set of test commands.

**With power off, verify R80 is absent and U2's interrupt output is isolated
from the ribbon before connecting it.** The Penzai bridge and both exercisers
drive J21 pin 11 low, even during reset and disarm. Fitting R80 can connect
two outputs together. Follow the [bench procedure](../../boards/bringup.md)
and keep the motherboard disarmed while changing FPGA images.

## Polling bridge

Penzai polls the bridge status register to learn when a response is available.
Each transfer requires both `READY` and `VALID`. The pin map calls J21.11
`irq`, but the FPGA uses it as a quiet guard (AB14, LVCMOS33, 4 mA, slow slew).
The virtual I/O (VIO) interrupt bit always reads zero.

Vivado checks the output buffer and its ground connection before writing an
image. [Bridge review](bridge_review.py) requires `irq-guard.tsv` and checks the
other pins against the [routed I/O reference](pins/routed-io.json).
Reserve `--legacy-irq-input` for reproducing timing on the original board.

### How software reset works

The Penzai AXI bridge receives register writes from software. It uses
`stop_ready` from the [clock divider](rtl/stream_link_host.sv) to stop the
forwarded clock cleanly.

1. A write to the live control register waits for phase 3, when both clock launch registers are low.
2. For warm reset (`CTRL = 3`), the socket reset pin asserts one 100 MHz cycle later. This gives the last falling edge time to reach the SRAM controls.
3. Reset releases at phase 2. Driving `pin_enable` low clears the pin immediately, even with the clock stopped.

While enabled, only a software request in the same clock domain can change
`rst_n`. That condition justifies the [lint exception](../../../verification/stream_link_host.vlt).
The standalone exercisers leave `stop_ready` unconnected. Use
`make verify-clock-stop` for shutdown and AXI checks and `make verify-startup`
for interruptions during traffic on the routed chip.

## Check software reset on a routed Penzai bridge

Use [matching Penzai and penzai-silicon checkouts](../../../docs/workspace.md#pair-the-hardware-and-runtime).
Keep the repositories side by side as `penzai/` and `penzai-silicon/` for
Vivado staging. For an older routed image, use its matching source archive
and the [read-only replay](../../../verification/README.md#recheck-a-relocated-layout).

In a fresh directory on the Vivado machine, run [stop_paths.tcl](stop_paths.tcl)
from Windows Command Prompt. It reads the completed checkpoint without changing it.

```bat
vivado -mode batch -source /path/to/stop_paths.tcl -tclargs /path/to/routed.dcp
certutil -hashfile /path/to/routed.dcp SHA256 > checkpoint-hash.txt
```

Copy the reports and hash file together. The checker compares them with the
local checkpoint and source manifest. A full link review also needs a
[physical build](../gf180-asic/README.md), FPGA files and
[channel inputs](../../../releases/README.md#historical-comparisons).
In the physical development shell, select a fresh evidence directory.
Set `BRIDGE_ROUTE` to the f100 export containing `host.ibs` and
`STOP_REPORTS` to the report directory above.

```sh
export PROFILE2_BUILD=build/asic/profile2-lean-18519922-mask05
export REVIEW_OUT=build/verification/my-link
export BRIDGE_ROUTE=/path/to/f100-export
export STOP_REPORTS=/path/to/stop-reports
make pcb-sim
make review-gates
```

Run the [warm-reset simulation](../../boards/sim/README.md#warm-reset-channel)
in the same shell. Check `$REVIEW_OUT/reset/summary.json` against the fitted
47 Ω R67. Then run `make review-link` to combine the FPGA reports, extracted
ASIC timing, board simulations and controlled reset checks.

The timing model assumes one receiver transition per edge. Check supply
excursions and repeated threshold crossings separately. The controlled
sequence requires four clocks in reset and four settling clocks. Disarm,
lock loss, power ramps and cable disconnection need their own checks.

## Standalone VIO exerciser

Run `make host-prepare` to stage the test image in `build/fpga/kr260-poll`.
The script generates its command ROM from the Python reference model, checks
54 physical ports and lists the exact Vivado inputs in a manifest. It verifies
an existing output directory before reuse. Set `HOST_RUN` to a fresh directory
when implementing a different version. This test image has its own controls
and timing. Use the [Penzai bench procedure](../../boards/bringup.md) for the
production bridge.

On the Windows Vivado 2025.2.1 machine, launch
`duty_launch.ps1 -SharedDirectory PATH -RunTag NAME` in PowerShell. Use a
new run name. The script verifies the inputs, builds the bitstream and
matching probes and copies reports back. Run `make host-review HOST_RUN=PATH`
to check the routed host, all 54 pins, setup, hold, pulse width and the return
sample. Hardware programming is a separate bench operation.

The ASIC exerciser uses 40 ns per word, a 23 ns high / 17 ns low forwarded
clock and +7.5 ns return sampling. Its 554 transfers include 341 response
bytes. It checks the `INFO` response, patterns at the boundaries of all four
banks, Q2_0 and SHERRY34 multiplies with 32-bit floating-point results and
CRC checksums. Validate the clock and sampling settings separately for the
[ECP5 module](../ecp5-accelerator/README.md).

[Pin assignments](pins/interface.json) · [Routed I/O reference](pins/routed-io.json) · [Bench and power sequence](../../boards/bringup.md)
