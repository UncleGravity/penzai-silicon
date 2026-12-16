# Carrier placement

Open [Shohin](shohin.kicad_pro) in KiCad 10. The [board](shohin.kicad_pcb) carries 280 components on top, twelve bare test pads and four mounting holes. J3–J7 are locked. Toggle User.1 for connector guides and User.2 for the installed CoB outline.

The [host interface](host.md) and [power network](routing.md) are routed. Use `make pcb-placement` to check schematic wiring, BOM, design rules, connectivity and parity. Use `make pcb-power` to verify the saved carrier results against this exact board.

## Mechanical references

Dimensions are in mm from the upper left, X right and Y down. Add (50, 50) for the KiCad coordinates.

| Feature | Datum | Reason |
| --- | --- | --- |
| Outline | 100 × 100, R2 corners | Preserve the [KR260 A02](../shared/references/mechanical/kr260-mechanics.json) alignment and SFP clearance. |
| M3 holes | (5, 5), (95, 18), (5, 95), (95, 95) | 3.2 bore, 7 hardware clearance diameter. |
| J3–J6 Pmods | Centers at X 20, 42.86, 65.72, 88.58 on the top edge | Both rows match the Würth 61301221021 pattern. Check pin 1 and simultaneous seating on the physical kit before ordering. |
| J7 ribbon | Center (60, 20), pin 1 (35.87, 21.27) | Reserve a 60 × 12 area for the 40-pin IDC assembly. |
| J1 | (60, 56), 180° | Pins 38–70 face the host, including 26 of 32 forward data lines. Rotate the module with the socket. |
| USB-C and RUN | Left edge, Y 66 and 85.5 | The port uses the HRO drawing’s 3.10 edge offset. The [switch footprint](../shared/footprints/Waferspace.pretty/SW_SPDT_PCM12_Edge.kicad_mod) omits five actuator silk lines that would extend past the board. The pads and package are unchanged. |

The [mating study](../shared/references/mechanical/pmod-mating-evidence.json) predicts 4.92–5.32 mm insertion at a 0.5 mm board gap using post tolerance alone. The [20 mm SFP accessory corridor](../shared/references/mechanical/assembly-access.json) leaves only 0.36 mm beside the board. Check the actual accessories, header orientation, support height and ribbon folds before locking down the interface.

## Power geometry

Use [JLC06161H-1080C](https://jlcpcb.com/impedance/), nominal 1.6 mm, ENIG. Top to bottom the layers carry signals, ground, I/O, core and AUX in separate regions, ground, then signals with a protected 5 V pour. Outer traces are 0.0764 mm from their reference planes. Each internal supply is 0.075 mm from ground. The exact dielectric sequence is in the board stackup. Confirm it with the fabricator.

U7 feeds the core from the right, U8 feeds I/O from the left. The 1206 banks stay outside the CoB. The eight local 0402 parts are 0.50 mm from the corresponding J1 pad edges. Keep the separate feedback connections to C20 and C26 and the short return loops described in the [power guide](schematic.md#place-the-supply-loops-first).

## Host placement

The seven buffers share a 9.5 mm horizontal pitch across two rows. U13 and U14 sit below the two data Pmods. U15 and U16 serve the ribbon, with their RC networks beside the inputs. U16 faces sideways to keep its outputs toward J1. U12 carries the clock and controls. U17 and U18 face the returns toward J5 and J6. U19–U21 share a centerline at X 92.5 near the right edge.

Keep the 32 individual 47 Ω data resistors available for tuning. The [host mapping](host.md#connections) routes ASIC bytes 3, 1, 2, 0 to U13–U16. Swapping the outer bytes shortens the longest forward data path from 140.94 mm to 58.83 mm compared with the straight-through trial. Across both legs of the 46 buffered paths, including bias branches, the selected layout uses 3,173 mm of signal copper and 204 signal vias.

## Fit and routing checks

- **Fit.** FreeCAD checked 280 populated bodies, 70 CoB contacts and 88 header tails. No unintended collision appeared at nominal dimensions. J1 has 0.10 mm to the CoB board. The closest Pmod assembly clearance is 0.175 mm. The mated J7 envelope clears nearby parts by 0.60 mm. The 300 mm right-exit ribbon trial clears the fan by 13 mm. Dry-fit all four Pmods together, check J7 polarity and verify the hardware and cable before assembly.
- **Fanout.** RN7 and RN8 sit beside U14. Sixteen Pmod data outputs use aligned escapes with nearby ground vias. The PG_ASIC and PERMIT traces run below the bias arrays. The data and clock routes stay on the two outer layers. Maintain 0.15 mm traces and at least 0.125 mm clearance for the socket escape.
- **Return paths.** The 46 buffered paths have 204 signal transitions. Distance to the nearest ground via is 1.00 mm at the median, 2.20 mm at the 95th percentile and 3.20 mm worst. A trace-center sample every 0.025 mm on the filled board found L2 or L5 ground except around the same net’s via and header lands. This screen does not bound simultaneous switching or crosstalk.
