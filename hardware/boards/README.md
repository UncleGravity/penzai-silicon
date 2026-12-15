# Prototype board fixtures

**Do not power Shohin from this motherboard.** The socket connects both positive supplies together. The [CoB board requirements](../../releases/gf180mcu/README.md#requirements-for-the-new-motherboard) call for separate, closely tracking rails. Use these layouts for geometry, link simulation and reference only.

The [motherboard](motherboard/kr260-motherboard.kicad_pro) connects a KR260 host to one accelerator at a time. Socket J1 accepts the wafer.space Run 2 chip-on-board module carrying Shohin or an [ECP5 FPGA module](ecp5-module/ecp5-module.kicad_pro) for testing the interface. The four-layer motherboard provides power and signals over the same 70 contacts. The ECP5 module has eight layers.

**Before connecting hardware**, read the [power and bring-up checks](bringup.md). Use only the 3.3 V socket board with the [polling KR260 configuration](../targets/kr260-host/README.md). Never apply 5 V to J1 or use the polling image with R80 fitted. It can connect two active drivers together.

## Inspect the boards

Open either project in KiCad 10. The schematics and layouts share project-relative libraries. Run commands from the repository root.

| Command | Local result |
| --- | --- |
| `make pcb-check` | Native schematic ERC, refilled board DRC and schematic parity, full socket pinout, critical population and board-local library resolution |
| `make pcb-baseline` | Also verify each saved layout and its full net-to-pin signature |
| `make pcb-sim` | Fresh route graphs, guard and branch checks, and staged KR260 pin settings |
| `make pcb-link-baseline HOST_RUN=…` | Historical IRQ-input comparison only. The polling output intentionally differs from that baseline |
| `make pcb-models PCB_VENDOR_DIR=…` | Restore or verify the two [optional Würth STEP models](shared/references/parts/README.md) for 3D review |
| `make pcb-fit` | Native model and populated ECP5/KR260 nominal-solid fit checks |
| `make pcb-fit-cob` | Check the populated CoB against a completed nominal fit on the same carrier |
| `make pcb-em` | Optional gerber2ems calibration runner |
| `make pcb-review` | Native electrical checks plus both hierarchical schematic PDFs |
| `make pcb-assembly` | Draft fabrication, stencil, BOM and placement files for the selected boards |

For populated fit checks, restore the two header models first. The remaining inputs are the KR260 STEP and native CoB board in `artifacts/boards/`. [Input paths and overrides](../../docs/research-inputs.md#populated-pcb-fit)

Set `KICAD_CLI` and `KICAD_PYTHON` when KiCad or its pcbnew interpreter are installed in a nonstandard location. The checks export to `build/boards/`. KiCad design rule checks on macOS require a desktop session.

## Electrical assumptions

- **Power** — R200 (30.0 kΩ) and R201 (6.49 kΩ) set a nominal 3.3735 V before the socket breaker. R210 (4.22 kΩ) and R211 (2.20 kΩ) set its overvoltage threshold.
- **Clock** — The 25 MHz ASIC profile uses a forwarded clock with 23 ns high and 17 ns low, with +7.5 ns return sampling. The ECP5 uses a separate host profile.
- **Ribbon** — Use the specified 300 mm ribbon. R97 damps the ASIC IRQ into U2. U2 pin 16 stays open. The FPGA drives J21.11 low with a 4 mA slow output after configuration. R126 provides a 2.2 kΩ pull-down.
- **Data and reset** — R127–R129 and C9–C11 form three 33 Ω / 33 pF series branches to ground on D17–D19 at U6. The [warm-reset simulation](sim/README.md#warm-reset-channel) uses [47 Ω at R67](manufacturing.md#assembly-and-sourcing) between U8 and the socket reset input. The five-via route passed the paired and crossed pad screens, including the slow 3.0 V corner. Confirm reset on assembled hardware.

[Bring-up and power acceptance](bringup.md) · [Assembly instructions](manufacturing.md) · [Retained Sherry copper and KR260 evidence](sim/link/retained-sherry.json) · [Part selections for three sets](shared/references/parts/fixed-socket-3v3-sourcing.json) · [Selected divider part numbers](shared/references/parts/socket-divider-3v37.json)

Manufacturing release requires part and frame CAM review, dummy-load supply checks and the stated electrical margins. Timing estimates apply to the modeled corners and board populations.
