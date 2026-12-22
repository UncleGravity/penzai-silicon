# Shohin P4 carrier

One KR260 drives one [Shohin](../../../README.md) on a wafer.space Run 2 half-size chip-on-board module (CoB). The [six-layer KiCad project](shohin.kicad_pro) connects four Pmods and a 40-pin ribbon through seven buffers. Follow the [schematic](schematic.md) from USB-C power to readback and check the [host byte order](host.md#connections).

**Use this board only with the five-VDD, three-DVDD die.** Look for `SHOHIN / P4` on the board. Check the die bond map independently. The three-VDD module fits the same socket but requires J1.19 and J1.54 on I/O. The [legacy fixture](../README.md#prototype-board-fixtures) shorts the positive rails together. Use the [assembly checklist](assembly.md) for quoting, header alignment and module orientation.

Run these commands from the repository root. Board reports go to `build/boards/shohin/`.

| Command | What it checks |
| --- | --- |
| `make pcb-check` | KiCad 10 ERC, BOM, host wiring, DRC after zone refill, connectivity, parity and the checks below from `pcb-power` |
| `make pcb-power` | DC error and SET fault limits from the parts list, plus [saved model results](carrier.json) bound to the board sources |
| `make pcb-power-replay` | Rerun all 84 startup cases with NumPy and ngspice. Compare the summary and write `startup.csv` |
| `make host-check` | Exercise both bridge profiles in Icarus Verilog |
| `make power-check` | Review the separate coupled die, package and workload screen |

## Where the power goes

| Regulated supply | Sense pair | Target | DC acceptance under load |
| --- | --- | ---: | ---: |
| Core (VDD) | TP8 / TP9 | 3.4002 V ±0.20% | 3.393400–3.407000 V |
| I/O (DVDD) | TP10 / TP11 | 3.3741 V ±0.25% | 3.365665–3.382535 V |

```text
core regulator ─ local bypass ─ J1 ─ contacts ─ CoB copper + 5 capacitors ─ wires ─ VDD
 I/O regulator ─ local bypass ─ J1 ─ contacts ─ CoB copper + 3 capacitors ─ wires ─ DVDD
    shared 0 V ─────────────── J1 ─ contacts ─ CoB ground ──────────────── wires ─ VSS, DVSS
```

Use the die bond map. The [CoB](https://github.com/wafer-space/chip-on-board-wire-bonded-pcbs/tree/8572b309f1fed3c847581968b0dd383083680082/run-2/1x0p5-cob) calls pins 9 and 62 I/O, 11 core, and 19 and 54 auxiliary. Wiring by those names would mix the rails.

| Domain | Socket pins in order | CoB bond fingers | Capacitors in pin order |
| --- | --- | --- | --- |
| VDD | 9, 19, 46, 54, 62 | 71, 61, 41, 26, 20 | C102, C106, C103, C105, C107 |
| DVDD | 11, 24, 44 | 6, 55, 36 | C104, C108, C101 |
| Common return | 10, 18, 25, 45, 53, 61 | Common copper | All eight returns |

On the module, fingers 72, 62, 42, 25 and 19 return the core currents. Fingers 5, 56 and 35 serve the I/O ring. All eight share the ground copper. Use 1 µF nominal per module capacitor as an assumption until the installed parts are verified. The additional carrier capacitors C38–C45 are 470 nF each.

## Operating constraints

Ramp both rails together. Core finishes 26.1 mV above I/O. Verify [DC accuracy, ripple, startup, unplug and thermal behavior](schematic.md#what-to-check-before-fitting-the-chip) with dummy loads. Keep the host isolated until both rails are continuously valid for 25 ms. Hold reset for at least four clocks and follow the [12.5 MHz host sequence](host.md). Check warm reset with the clock stopped low.

Use `make host-prepare` for the first 12.5 MHz bridge. Reserve `make host-prepare-centered` for the 25 MHz evaluation. Passing the carrier startup model alone cannot establish the on-die voltage or link margin under load.

[Power routing](routing.md) · [Mechanical fit](placement.md) · [Parts](bom.csv) · [Pin map](host.csv)
