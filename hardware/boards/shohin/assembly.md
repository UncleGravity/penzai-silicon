# Carrier assembly

One 100 × 100 mm board takes 280 parts. Use **275 top-side placements** for the factory and hand-fit the five host headers. The [full BOM](bom.csv) includes both groups. Filter both the order BOM and pick-and-place file to the same 275 references. The twelve test points are bare pads.

## Before placing an order

| Item | Check in the quote and production preview |
| --- | --- |
| Board | Six layers, 1.6 mm, green mask, white legend, ENIG, [JLC06161H-1080C](https://jlcpcb.com/impedance/). Keep the [stackup and connector datums](placement.md). Use a routed perimeter with R2 corners. Copper approaches the edge to 0.3005 mm. Avoid V-scoring. |
| Handling | Use [Standard PCBA](https://jlcpcb.com/capabilities/pcb-assembly-capabilities) with [fabricator-added rails, optical marks and tooling holes](https://jlcpcb.com/help/article/pcb-panelization). Request at least 5 mm rails along the top and bottom. Keep tabs off J2 and SW1. Return clean edges before the Pmods are fitted. The mounting holes and test pads serve other purposes. |
| Fine pitch | Confirm the [fabricator accepts](https://jlcpcb.com/capabilities/pcb-capabilities) the 0.20 × 0.70 mm lands on J1 and 0.20 × 0.60 mm lands on U1. These are narrower than its generic 0.25 mm pad guidance. Keep the 0.15 mm mask webs. Check the stencil at J1 and the split exposed-pad apertures on U1, U7 and U8. |
| USB-C | Include J2 in top assembly even though it has through-hole tabs. Confirm all four plated shell slots will be soldered. Their 0.15 mm nominal annular ring is at the multilayer minimum. Check wetting on the component side. |
| Pmods | Ask for **1.02 ±0.05 mm finished diameter** on the 48 round solder holes at J3–J6 per [Würth](https://www.we-online.com/components/products/datasheet/61301221021.pdf). General plated-hole tolerance is wider. These headers are soldered. Review actual fit if the tighter tolerance is unavailable. |
| Orientation | Compare body markings and actual pads in the [assembly preview](https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2). With Pmods up, J1 and U1 pin 1 face lower right, U7 lower right and U8 upper left. D5 cathode faces down. |

## Hand assembly and first power

1. With power disconnected, dry-fit J3–J6 as a set and check pin 1 at lower right. Keep the PCB supported. The four right-angle headers should seat together without force. Install J7 with its notch toward J1 and pin 1 at lower left. Check the red stripe at both ends of the [300 mm ribbon](placement.md).
2. Verify R80 is fitted and J7.11 is isolated from J1.26. Check [SW1](https://www.ckswitches.com/media/1424/pcm.pdf#page=2) with a meter. Toward the Pmods closes 1–2, grounding PERMIT and disabling the chip supplies. Away from the Pmods closes 2–3 for RUN. USB keeps the auxiliary supply live.
3. Leave the CoB out for the [dummy-load tests](schematic.md#first-power-up-without-the-cob). Disconnect power again before mating. Verify the five-core, three-I/O [bond map](README.md#where-the-power-goes) and match the module to the **lower-right J1 pad 1**. A half turn could apply a supply to a signal pin. Check seating without pressure on the die.
4. Start with the [12.5 MHz profile](host.md#link-timing) and verify reset, idle and loaded rail voltages before increasing speed.
