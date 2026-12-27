# KR260 host

The [Shohin carrier](../../boards/shohin/host.md#connections) uses four Pmods
and a ribbon. The polling bridge sends a 32-bit word to the chip and receives
a byte per ready clock. It swaps the outer two write bytes to match the PCB.
Software keeps normal byte order.

**Keep R80 fitted on D14.** The FPGA drives J21.11 low even during reset.
With power off, verify that J7.11 is isolated from the ASIC IRQ at J1.26.
Keep the carrier disarmed while changing FPGA configuration.

## Simulate the bridge

Place [Penzai](../../../docs/workspace.md#pair-the-hardware-and-runtime) beside
this checkout or set `PENZAI` to its directory. Run these commands from the
repository root. They never load an image or contact the board.

| Command | Result |
| --- | --- |
| `make host-prepare` | [12.5 MHz bring-up](shohin/bringup/) in `build/fpga/shohin/bringup` |
| `make host-prepare-centered` | [25 MHz evaluation](shohin/centered/) in `build/fpga/shohin/centered` |
| `make host-check` | Stage both profiles and test pins, reset, backpressure and disarm in Icarus |
| `make verify-clock-stop` | Sweep both clock dividers through each shutdown phase and skew the AXI writes |
| `make verify-bridge` | Run both profiles against the powered gate netlist and PDK models, including arithmetic, interruptions and recovery |

The [staging script](../../boards/shohin/stage_host.py) checks every file
against the selected `sources.sha256` manifest. Each profile contains the
exact inputs specific to that route. Shared files come from Penzai. The
stage contains only FPGA build and simulation sources. The Penzai runtime
stays in its own checkout. Set `SHOHIN_BRINGUP` or `SHOHIN_CENTERED` to use
a fresh output path if the existing files differ.

## Polling and reset

The AXI bridge accepts a transfer when READY and VALID are both high.
Poll for responses. The signal named `irq` in the [pin map](pins/interface.json)
is the quiet guard on AB14. VIO reads the interrupt bit as zero.

A controlled stop waits until the last forwarded pulse is complete.
Warm reset asserts one 100 MHz cycle later. The host sends four reset clocks
and four settling clocks. Ignore the first idle return beat. Abrupt power
loss requires separate checks. See [clock phases and allowances](../../boards/shohin/host.md#link-timing)
and the [package protocol](../../../docs/spec/physical-link.md).

## Programming images

The local P4 builds live under `build/fpga/shohin/phase1/firmware/`.
Start with `shohin-bringup` and keep `shohin-centered` for 25 MHz testing.
Keep each Bootgen binary, device tree overlay and `shell.json` together.
Run `shasum -a 256 -c SHA256SUMS` in the parent `phase1` directory.
The [staging commands](#simulate-the-bridge) prepare sources only.

Both images use the reviewed routed checkpoints. Offline checks covered
FPGA timing, configuration payloads and overlay references. The live
device tree and actual hardware still need verification. Keep SW1 off
during configuration and verify the byte order and guard before enabling
the link. Do not use the legacy R80 removal procedure.

The [firmware recipe](shohin/export/README.md) audits the two archived P4 checkpoints before exporting images.

## Historical fixture

The standalone VIO exerciser and straight-through tops in [rtl/](rtl/) target
the [single-supply fixture](../../../verification/boards/legacy/README.md). Its R80 removal procedure
applies only to that fixture. Never power Shohin from it.

Use `make host-legacy-prepare` and `make host-legacy-review HOST_RUN=PATH`
to stage and audit the historical VIO image. `make pcb-fixtures` and
`make legacy-review-link` use the corresponding historical board evidence.
