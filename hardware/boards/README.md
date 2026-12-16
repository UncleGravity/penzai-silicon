# Carrier boards

Use the [Shohin P4 carrier](shohin/README.md) for the five-VDD, three-DVDD pinout. **Check the actual die bond map before connecting a module.** Other revisions fit the same socket and put J1.19 and J1.54 on different supplies. Keep the [matching host configuration](shohin/host.md) and R80 fitted on D14.

| From the project root | Result |
| --- | --- |
| `make pcb-check` | KiCad 10 schematics, BOM, 46 buffered paths, refilled layout, parity and saved board results |
| `make pcb-power` | DC calculations and saved P4 carrier results with Python only |
| `make pcb-power-replay` | Fresh ngspice simulation of the shared ramp and delayed or missing regulators |
| `make power-check` | Separate coupled voltage review for the chip and package |

Set `KICAD_CLI` if KiCad is outside the shell path. Review the [acceptance tests](shohin/schematic.md#what-to-check-before-fitting-the-chip) before proceeding to hardware.

## Prototype board fixtures

**The following files are for the legacy fixed-supply board and ECP5 module only. Never power Shohin on this motherboard.** Its J1 socket connects VDD and DVDD together. Use the layouts for reference and simulation.

The [four-layer motherboard](motherboard/kr260-motherboard.kicad_pro) and [eight-layer ECP5 board](ecp5-module/ecp5-module.kicad_pro) share a 70-contact interface. For these fixtures see [bring-up](bringup.md). The historical polling image requires R80 omitted. Loading it with the wrong assembly can connect two active drivers together.

### Inspect the fixtures

Open either project in KiCad 10. The schematics and layouts share project-relative libraries. Run commands from the repository root.

| Command | Local result |
| --- | --- |
| `make pcb-legacy-check` | Native schematic ERC, refilled board DRC and schematic parity, full socket pinout, critical population and board-local library resolution |
| `make pcb-legacy-baseline` | Also verify each saved layout and its full net-to-pin signature |
| `make pcb-legacy-sim` | Fresh route graphs, guard and branch checks, and staged KR260 pin settings |
| `make pcb-legacy-link-baseline HOST_RUN=…` | Historical IRQ-input comparison only. The polling output intentionally differs from that baseline |
| `make pcb-models PCB_VENDOR_DIR=…` | Restore or verify the two [optional Würth STEP models](shared/references/parts/README.md) for 3D review |
| `make pcb-legacy-fit` | Native model and populated ECP5/KR260 nominal-solid fit checks |
| `make pcb-legacy-fit-cob` | Check the populated CoB against a completed nominal fit on the same carrier |
| `make pcb-em` | Optional gerber2ems calibration runner |
| `make pcb-legacy-review` | Native electrical checks plus both hierarchical schematic PDFs |
| `make pcb-legacy-assembly` | Draft fabrication, stencil, BOM and placement files for the selected boards |

For populated fit checks, restore the two header models first. The remaining inputs are the KR260 STEP and native CoB board in `artifacts/boards/`. [Input paths and overrides](../../docs/research-inputs.md#populated-pcb-fit)

Set `KICAD_CLI` and `KICAD_PYTHON` when KiCad or its pcbnew interpreter are installed in a nonstandard location. The checks export to `build/boards/`. KiCad design rule checks on macOS require a desktop session.

### Electrical assumptions for the fixtures

- **Power** — R200 (30.0 kΩ) and R201 (6.49 kΩ) set a nominal 3.3735 V before the socket breaker. R210 (4.22 kΩ) and R211 (2.20 kΩ) set its overvoltage threshold.
- **Clock** — The 25 MHz ASIC profile uses a forwarded clock with 23 ns high and 17 ns low, with +7.5 ns return sampling. The ECP5 uses a separate host profile.
- **Ribbon** — Use the specified 300 mm ribbon. R97 damps the ASIC IRQ into U2. U2 pin 16 stays open. The FPGA drives J21.11 low with a 4 mA slow output after configuration. R126 provides a 2.2 kΩ pull-down.
- **Data and reset** — R127–R129 and C9–C11 form three 33 Ω / 33 pF series branches to ground on D17–D19 at U6. The [warm-reset simulation](sim/README.md#warm-reset-channel) uses [47 Ω at R67](manufacturing.md#assembly-and-sourcing) between U8 and the socket reset input. The five-via route passed the paired and crossed pad screens, including the slow 3.0 V corner. Confirm reset on assembled hardware.

[Bring-up and power acceptance](bringup.md) · [Assembly instructions](manufacturing.md) · [Retained Sherry copper and KR260 evidence](sim/link/retained-sherry.json) · [Part selections for three sets](shared/references/parts/fixed-socket-3v3-sourcing.json) · [Selected divider part numbers](shared/references/parts/socket-divider-3v37.json)

Manufacturing release requires part and frame CAM review, dummy-load supply checks and the stated electrical margins. Timing estimates apply to the modeled corners and board populations.
