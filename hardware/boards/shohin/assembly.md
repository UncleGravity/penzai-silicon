# Carrier assembly

The 100 × 100 mm carrier takes **281 parts**. The [design BOM](bom.csv) includes all factory and hand-fitted parts. Leave TP1–TP14 bare.

## Local manufacturing files

From the project root, generate **one** package. Use its `shohin-fab.zip`, `shohin-bom.csv` and `shohin-cpl.csv` together. Verify with `shasum -a 256 -c SHA256SUMS` inside the chosen directory. Each package includes `REVIEW.md`, `orientation.csv` and `hand-fit.csv`. No files are uploaded.

| Command | Factory placements / codes | Fit by hand | Under `build/boards/shohin/` |
| --- | --- | --- | --- |
| `make pcb-order` | 276 / 71 | J3–J7 | `order/` |
| `make pcb-order-hand-fit-u11` | 275 / 70 | J3–J7 and U11 | `order-hand-fit-u11/` |

Use `make pcb-stock BOARDS=3` for a separate online inventory check. Add `HAND_FIT_U11=1` for the second package. Confirm allocation of the exact [HCTL socket](https://jlcpcb.com/partdetail/C19089262), part minimums and feeder losses at quoting.

**U11 is required before power.** If [TLV9022DR](https://www.ti.com/product/TLV9022/part-details/TLV9022DR) is unavailable for machine assembly, the second package leaves its eight pads unpasted and excludes it from the factory BOM and CPL. Inspect the actual stencil preview. Solder the exact SOIC-8 comparator at (58, 72) mm from the upper left with pin 1 northwest. Inspect every joint before connecting USB or the KR260. Never operate without rail tracking.

## Before placing an order

| Item | Check in the quote and production preview |
| --- | --- |
| Board | Six layers, 1.6 mm, green mask, white legend, ENIG, [JLC06161H-1080C](https://jlcpcb.com/impedance/). Keep the [stackup and connector datums](placement.md). Use a routed perimeter with R2 corners. Copper approaches the edge to 0.3005 mm. Avoid V-scoring. |
| Handling | Use [Standard PCBA](https://jlcpcb.com/capabilities/pcb-assembly-capabilities) with [fabricator-added rails, optical marks and tooling holes](https://jlcpcb.com/help/article/pcb-panelization). Request at least 5 mm rails along the top and bottom. Keep tabs off J2 and SW1. Return clean edges before the Pmods are fitted. The mounting holes and test pads serve other purposes. |
| Fine pitch | Confirm the [fabricator accepts](https://jlcpcb.com/capabilities/pcb-capabilities) the 0.20 × 0.70 mm lands on J1 and 0.20 × 0.60 mm lands on U1. These are narrower than its generic 0.25 mm pad guidance. Keep the 0.15 mm mask webs and tent the vias on both faces. Check the stencil at J1 and the split exposed-pad apertures on U1, U7 and U8. |
| USB-C | Include J2 in top assembly even though it has through-hole tabs. Confirm all four plated shell slots will be soldered. Their 0.15 mm nominal annular ring is at the multilayer minimum. Check wetting on the component side. |
| Pmods | Ask for **1.02 ±0.05 mm finished diameter** on the 48 round solder holes at J3–J6 per [Würth](https://www.we-online.com/components/products/datasheet/61301221021.pdf). [General plated-hole tolerance](https://jlcpcb.com/capabilities/pcb-capabilities) is wider. Confirm the tighter tolerance for all 48 soldered holes before ordering. These headers are soldered. Review actual fit if the tighter tolerance is unavailable. |
| Orientation | Compare body markings and actual pads in the [assembly preview](https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2). With Pmods up, J1, U1 and U7 pin 1 face lower right, U8 and U11 upper left, U12–U16 upper right and U17–U18 lower left. D5 cathode faces down. Check J2 opens left and SW1 terminal 1 is up. |

## Hand assembly and first power

With Pmods up, each probe pair has **positive on the left, ground 2.54 mm to the right**. Confirm continuity before attaching grounded probes. Positions below are in mm right and down from the upper-left corner. The CPL uses negative Y on the board.

| Signal | Positive | Ground | Positive pad (X, Y) | Target |
| --- | --- | --- | --- | --- |
| Core | TP8 | TP9 | 68.73, 64.25 | 3.4002 V ±0.20% |
| I/O | TP10 | TP11 | 44.73, 49.75 | 3.3741 V ±0.25% |
| REF33 | TP6 | TP13 | 46.60, 88.00 | 3.300 V |
| SET_BUS | TP7 | TP14 | 69.50, 86.00 | 3.344 V |

1. With power disconnected, dry-fit J3–J6 as a set and check pin 1 at lower right. Keep the PCB supported. The four right-angle headers should seat together without force. Install J7 with its notch toward J1 and pin 1 at lower left. Check the red stripe at both ends of the [300 mm ribbon](placement.md).
2. Check U11, R7 (35.7 kΩ), R80 (47 Ω) and R143 (5.1 Ω). Verify J7.11 is isolated from J1.26. Check [SW1](https://www.ckswitches.com/media/1424/pcm.pdf#page=2) with a meter. Toward the Pmods closes 1–2, grounding PERMIT and disabling the chip supplies. Away from the Pmods closes 2–3 for RUN. USB keeps the auxiliary supply live.
3. Leave the CoB out for the [dummy-load tests](schematic.md#first-power-up-without-the-cob). Disconnect power again before mating. Verify the [five VDD and three DVDD contacts](README.md#where-the-power-goes) and match the module to the **lower-right J1 pad 1**. A half turn could apply a supply to a signal pin. Check seating without pressure on the die.
4. Follow the [start, stop and recovery sequence](host.md#bench-checks). Start the KR260 first with SW1 OFF. Connect USB, clear any pending ARM request and begin with the [12.5 MHz profile](host.md#link-timing). Verify reset, idle and loaded rail voltages before increasing speed.
