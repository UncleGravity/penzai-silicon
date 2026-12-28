# Shohin carrier

[Open in KiCad 10](shohin.kicad_pro) · [System map](shohin.kicad_sch) · [Layout](shohin.kicad_pcb) · [BOM](bom.csv) · [Pin map](host.csv)

A 100 × 100 mm evaluation carrier for one KR260 and one Shohin **P4** module. The USB-C port powers the board. Four Pmod headers and a ribbon carry the data and control signals. Open the project with the [shared footprint library](../shared/footprints) beside it.

[Power and startup](schematic.md) · [KR260 link](host.md) · [Placement](placement.md) · [Routing](routing.md) · [Assembly](assembly.md) · [Verification](../../../verification/boards/README.md)

**Check the bond map before inserting a module.** Only the five-core, three-I/O die belongs here. J1.19 and J1.54 supply the core. The mechanically compatible earlier module uses different connections.

## Reading the board

![Component side with the KR260 above. Pin 1 is lower right on J3–J6 and J1, lower left on J7. The core, I/O, reference and setpoint probe pairs have ground on the right.](diagrams/carrier-map.svg)

With the four Pmods up, the IDC notch points down. Pin 1 is lower right on J1 and J3–J6, lower left on J7. The front names carrier connectors. The back names their KR260 mates. Both use physical data lanes, as do the schematic nets. The FPGA swaps the outer write bytes.

| Carrier | KR260 | Physical lanes | At the chip |
|---|---|---|---|
| J3 | J2 | D00–07 | D24–31 |
| J4 | J18 | D08–15 | D08–15 |
| J5 | J19 | Q0–7 | Q0–7 |
| J6 | J20 | Clock, handshake and host supervision | R143 is 5.1 Ω between J6.3 and U12.2 |
| J7 | J21 | D16–23, D24–31 and reset | D16–23, D00–07 and reset |

The seven buffers share a centerline 38 mm from the top at 10.4 mm pitch. From left to right they are U13, U14, U17, U15, U12, U18 and U16. The two return buffers face the host. Each 100 nF capacitor has its own power and ground vias. The input clock stays on top copper. L2 and L5 serve as ground references for the outer signal layers.

## Where the power goes

Separate core and I/O regulators face the socket from opposite sides. Each senses its output at a capacitor. The quiet reference and tracking components sit along the bottom.

| Rail | Measure + / ground | Target at the carrier | J1 contacts |
|---|---|---|---|
| Core | TP8 / TP9 | 3.4002 V ±0.20% | 9, 19, 46, 54, 62 |
| I/O | TP10 / TP11 | 3.3741 V ±0.25% | 11, 24, 44 |

Probe REF at TP6 / TP13 (3.300 V) and SET at TP7 / TP14 (3.344 V). All four probe pairs are **positive on the left**, with 2.54 mm spacing. SW1 stops the chip rails. USB still feeds AUX. The green light indicates PG_ASIC.

## Before power

- Use centered M3 hardware up to 7 mm outside diameter at H1–H4. The outer layers reserve at least 4 mm from each hole center.
- Use 1.6 mm, six layers, JLC06161H-1080C, ENIG and a routed perimeter. Keep the 0.15 mm mask webs. Confirm the 0.20 mm lands at J1 and U1, J2 shell slots and removable assembly rails with tooling and fiducials.
- Specify all 48 J3–J6 plated holes at [1.02 ±0.05 mm finished diameter](https://www.we-online.com/components/products/datasheet/61301221021.pdf) in the PCB remarks. [JLCPCB](https://jlcpcb.com/capabilities/pcb-capabilities) lists a wider default tolerance and reserves ±0.05 mm for press-fit holes. Confirm that tolerance for these soldered headers before ordering.
- The BOM has 276 top-side factory parts and five hand-fitted headers. Verify the assembled R7 and U11 before power. U11 is at (58, 72) mm, pin 1 northwest. Before soldering, dry-fit all four Pmods together against the unpowered host. Support the board and check the straight-through 300 mm ribbon. Use the right exit at the host.
- Start with dummy loads, **no CoB**. Check startup skew, cycling, tracking, power-off separation and USB removal. Verify the host sense signal against actual bank voltage during host shutdown. J6.11 is downstream of a switch. The 3.05 V fault case can leave return drive enabled.
- Disconnect all power to fit the module. Start the KR260 first, SW1 off. Supply regulated USB-C power at 4.85–5.15 V at J2, at least 1 A. Start at 12.5 MHz. Keep four reset clocks, four settling clocks and the first idle beat. Stop transfers, disarm, check isolation, turn SW1 off and disconnect USB before stopping the host.

25 MHz is a lab target. Check the clock on both sides of U12, data settling, loaded returns at J5.1, J5.2 and J6.2, and actual regulator temperatures before increasing speed. The model assumes eight nominal 1 µF module capacitors. The sampled 85 °C clock budget passes with little reserve. The 125 °C stress budget fails.

## Quick checks

Run `make pcb-check` with KiCad 10. For fabrication, run `make pcb-order` with KiCad 10.0.7 and Shapely 2. Set `KICAD_CLI` if needed. This runs the [manufacturing checks](../../../verification/boards/README.md#manufacturing) and produces a local package in `build/boards/shohin/order/`. Review the package instructions before sharing files. Use the [assembly guide](assembly.md) to choose a single package.

[review.json](review.json) identifies the board and the measured inputs to the checks. [carrier.json](carrier.json) records the earlier carrier used at ASIC submission. It stays with the locked ASIC manifest and does not describe this PCB.
