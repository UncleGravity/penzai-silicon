# Carrier placement

Open [Shohin](shohin.kicad_pro) in KiCad 10. The [board](shohin.kicad_pcb) carries 281 components on top, 14 bare test pads and four mounting holes. Keep J3–J7 fixed relative to the outline. Toggle User.1 for connector guides and User.2 for the installed CoB outline.

The [host interface](host.md) and [power network](routing.md) are routed. Use `make pcb-placement` to check schematic wiring, BOM, design rules, connectivity and parity. Use `make pcb-power` for the power review and `make pcb-dfm` for the manufacturing plots.

## Mechanical references

Dimensions are in mm from the upper left, X right and Y down. Add (50, 50) for KiCad coordinates. Negate board-relative Y for the [factory placement file](assembly.md).

| Feature | Datum | Reason |
| --- | --- | --- |
| Outline | 100 × 100, R2 corners | Preserve the [KR260 A02](../shared/references/mechanical/kr260-mechanics.json) alignment and SFP clearance. |
| M3 holes | (5, 5), (95, 18), (5, 95), (95, 95) | 3.2 bore. Use centered hardware up to 7 mm outside diameter. |
| J3–J6 Pmods | Centers at X 20, 42.86, 65.72, 88.58 on the top edge | Both rows match the Würth 61301221021 pattern. Check pin 1 and simultaneous seating on the physical kit before ordering. |
| J7 ribbon | Center (60, 20), pin 1 (35.87, 21.27) | Reserve a 60 × 12 area for the 40-pin IDC assembly. |
| J1 | (58, 57), 180° | Pin 1 faces lower right. With power disconnected, fit only the CoB with five VDD and three DVDD contacts. |
| USB-C and RUN | Left edge, J2 (3.10, 64) and SW1 (2.30, 83) | The 20 × 12 plug envelope extends 2.77 below the PCB. Leave the left edge clear for the plug and switch travel. |

The [mating study](../shared/references/mechanical/pmod-mating-evidence.json) predicts 4.92–5.32 mm insertion at a 0.5 mm board gap using post tolerance alone. The [20 mm SFP accessory corridor](../shared/references/mechanical/assembly-access.json) leaves only 0.36 mm beside the board. Check the actual accessories, header orientation, support height and ribbon folds before locking down the interface.

## Power geometry

Use [JLC06161H-1080C](https://jlcpcb.com/impedance/), nominal 1.6 mm, ENIG. Top to bottom the layers carry signals, ground, I/O, core and AUX in separate regions, ground, then signals with a protected 5 V pour. Outer traces are 0.0764 mm from their reference planes. Each internal supply is 0.075 mm from ground. The exact dielectric sequence is in the board stackup. Confirm it with the fabricator.

U7 feeds the core from the right, U8 feeds I/O from the left. The 1206 banks stay outside the CoB. Eight local 0402 capacitors bypass the J1 supply contacts. Keep the separate feedback connections to C20 and C26 and the short return loops described in the [power guide](schematic.md#place-the-supply-loops-first).

## Host placement

The seven buffers share Y = 38 at 10.4 mm pitch. U17 and U18 face the host. Each 100 nF bypass has its own power and ground vias and a 0.36 mm connection to the buffer.

| Left to right | U13 | U14 | U17 | U15 | U12 | U18 | U16 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Host connector | J3 | J4 | J5 | J7 | J6/J7 | J6 | J7 |
| Function at the chip | Write 24–31 | Write 8–15 | Read 0–7 | Write 16–23 | Clock and controls | Return controls | Write 0–7 |

The [FPGA swaps the outer write bytes](host.md#connections) to keep chip-side routes short. Keep the individual 47 Ω write resistors for tuning. R143 (5.1 Ω) sits beside J6.3. The clock reaches U12 on top copper.

## Fit and routing checks

- **Populated fit.** FreeCAD found no unintended intersections at nominal dimensions across 281 bodies, 70 CoB contacts, 88 header tails and 48 host posts. At the 2 mm module gap, J1 clears the CoB by 0.10 mm. The nearest other part, R135, clears C106 by 1.41 mm. The closest Pmod clearance is 0.175 mm. Dry-fit all four headers together with both boards unpowered.
- **Ribbon.** The 60 × 12 × 18 mm mated J7 envelope clears R53 by 1.00 mm. Use a straight-through 300 mm cable. With the host above the carrier, exit KR260 J21 to the right. The nominal 10 mm bend radius leaves 12.98 mm above the fan. Check the stripe, airflow and fold on the actual kit.
- **Return paths.** Across 46 buffered signals, the 92 legs and their branches use 3,161.97 mm of copper and 157 vias. A centerline check at 126,910 locations found no unrelated openings on L2 or L5. This check cannot rule out crosstalk. Probe the clock and returns during [bring-up](host.md#bench-checks).
