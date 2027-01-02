# KR260 host

The KR260’s FPGA connects its Arm processor to the [Shohin carrier](../../boards/shohin/host.md#connections) through four Pmods and a ribbon. Each ready clock can carry one 32-bit word to Shohin and one byte back. The FPGA [staggers the four write bytes](../../boards/shohin/host.md#link-timing) to spread current demand and swaps the outer two to match the wiring. Software keeps normal byte order.

**Keep R80 fitted on D14.** The R80 warnings in `kr260_asic_bridge_top.v` and `bridge_timing.tcl` refer to the [single-supply fixture](#single-supply-fixture). On the Shohin carrier, R80 is a 47 Ω data resistor. The FPGA drives J21.11 low even in reset. With power off, verify that J7.11 is isolated from the ASIC IRQ at J1.26.

## Simulate the bridge

Run from the repository root in `nix develop .#core`. These commands use the public checkout and never access a device.

| Command | Result |
| --- | --- |
| `make host-check` | Stage both profiles and test pins, reset, backpressure and disarm in Icarus |
| `make verify-clock-stop` | Sweep both clock dividers through each shutdown phase and skew the AXI writes |
| `make host-prepare` | Stage [12.5 MHz bring-up](shohin/bringup/) sources in `build/fpga/shohin/bringup` |
| `make host-prepare-centered` | Stage [25 MHz evaluation](shohin/centered/) sources in `build/fpga/shohin/centered` |

The [staging script](../../boards/shohin/stage_host.py) checks each profile’s `sources.sha256`. The generated `penzai/` and `penzai-silicon/` directories preserve the paths recorded by Vivado. All sources come from this checkout. Set `SHOHIN_BRINGUP` or `SHOHIN_CENTERED` to a fresh directory if an existing stage differs.

For powered gate simulation, first [select a routed ASIC build](../gf180-asic/README.md#choose-a-layout) in the physical shell. `make verify-bridge` needs the PDK models and `$PROFILE2_BUILD/candidate/chip_top.pnl.v` by default. It checks both profiles through arithmetic, interruptions and recovery.

## Polling and reset

The [AXI bridge](shohin/common/axi_asic_bridge.sv) accepts a transfer when READY and VALID are both high. The [driver](../../../runtime/drivers/asic_kr260.cpp) polls `STATUS` at offset `0x08` for a byte (bit 1) or a full word (bit 4). Bit 2 (interrupt) always reads zero. The [pin](pins/interface.json) named `irq` is a guard wire held low by AB14.

A controlled stop waits for the last forwarded pulse to complete. Warm reset asserts one 100 MHz cycle later. The host sends four reset clocks and four settling clocks. Ignore the first idle return beat. Abrupt power loss requires separate checks. See [clock phases and allowances](../../boards/shohin/host.md#link-timing) and the [package protocol](../../../docs/spec/physical-link.md).

## Programming images

The source staging commands stop before firmware generation. For hardware tests, use one of these private inputs.

- A reviewed bundle under `artifacts/boards/shohin/phase1/`.
- A [fresh export](shohin/export/README.md#reproduce) under `$work/result/`, generated from the routed Vivado checkpoints.

Run `shasum -a 256 -c SHA256SUMS` from the bundle root. Keep the Bootgen binary, device tree overlay and `shell.json` together in each `firmware/` subdirectory. Start with **shohin-bringup** at 12.5 MHz. Reserve **shohin-centered** for 25 MHz evaluation.

Both images passed offline timing, payload and overlay checks. Verify the overlay against the live device tree and test the link on the assembled hardware. Keep SW1 OFF and the bridge disarmed during configuration. Verify byte order and the quiet guard before enabling the link. Follow the [bench sequence](../../boards/shohin/host.md#bench-checks).

## Single-supply fixture

The Virtual I/O (VIO) exerciser and straight-through modules in [rtl/](rtl/) target the [single-supply fixture](../../../verification/boards/legacy/README.md). **Never power Shohin from that fixture.** Neither Shohin firmware image uses the standalone [IRQ filter](rtl/irq_level_filter.md).

Use `make host-legacy-prepare` and `make host-legacy-review HOST_RUN=PATH` to stage and audit the fixture’s VIO image. `make pcb-fixtures` restores the corresponding boards. For `make legacy-review-link`, set `LEGACY_PENZAI` to the archived bridge used for the measurements. That fixture launches write data in two groups.
