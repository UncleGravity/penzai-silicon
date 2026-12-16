# Fixed-supply fixture fabrication and assembly

**Legacy fixtures only.** The assembly exporter pairs the fixed-supply motherboard with its ECP5 module. It cannot produce a [Shohin P4 carrier](shohin/README.md). Never connect the split-supply chip to these fixtures.

**Fabrication hold for the 3.3 V ASIC.** The previous assembly package puts
5 V on all eight socket supply contacts. The revised 3.3 V motherboard and
matching module have routed CAD and fresh native checks. The draft exporter uses the revised fixed-socket pair. Release requires the supply, sourcing and assembly reviews. [Routed boards and power review](README.md)
and [changed-part stock for three sets](shared/references/parts/fixed-socket-3v3-sourcing.json).

Use separate JLCPCB Standard PCBA jobs for **three motherboards and three modules**,
with manual fitting of the motherboard headers and switches after depanelization.
Public stock observations are unreserved; final checkout and consignment receipt
determine the inventory available to each job.

## Stackups and routing rules

Both boards use nominal 1.6 mm FR-4, ENIG, green mask, 1 oz outer and 0.5 oz
inner copper. The complete construction and proposed rules are in
[stackup-and-rules.json](shared/fabrication/stackup-and-rules.json), transcribed from
[JLCPCB's stackups](https://jlcpcb.com/impedance).

| Board | Stackup | Copper roles, top to bottom |
|---|---|---|
| 100 × 100 mm motherboard | Four-layer JLC04161H-3313 | Signal/power — GND — GND — signal/power |
| 60 × 60 mm module | Eight-layer JLC08161H-3313 | Signal — GND — signal — GND — power — signal — GND — signal |

Both boards have 0.0994 mm outer dielectric gaps. Module In2.Cu and In5.Cu
have 0.1000 mm to their nearest ground planes; In3.Cu is additional GND and
In4.Cu carries power. Preserve reference continuity through the filled geometry,
including local source-field ground fill and antipad corridors.

Both boards use JLCPCB's nominal 1.6 mm order category; the published finished
labels are **1.56 mm ±10%** for the motherboard and **1.57 mm ±10%** for the module.
Published copper-plus-dielectric sums are 1.5642 mm
for the motherboard and **1.5736 mm** for the module. The eight-layer calculator
record uses Dk 4.1 for outer 3313, 4.36 for the 0.10 mm cores, 4.16 for internal
2116 prepregs, and 4.41 for the 0.30 mm center core. These values replace the
older generic module Dk assumption. The motherboard's 1.265 mm core uses Dk 4.42.
Both exact constructions were rechecked against the [public calculator](https://jlcpcb.com/pcb-impedance-calculator/)
metadata on 2026-10-27; source identities are in the JSON. Keep the named
construction and check finished thickness, impedance and mechanical tolerances
on the normal production drawing; do not alter
dielectric values to force a 1.600 mm arithmetic sum.

| Feature | Starting rule |
|---|---|
| Default signal width / clearance | 0.20 / 0.15 mm |
| Module application signals, excluding `link_clk`/`c2h_clk` | 0.125 / 0.15 mm |
| Local fine-pitch escape | 0.10 / 0.10 mm |
| Motherboard default via land / drill | 0.60 / 0.30 mm |
| Motherboard local return escape via land / drill | 0.45 / 0.20 mm. The revised board requires a filled and capped via beside RN23.1. |
| Module BGA via land / drill | 0.45 / 0.20 mm, epoxy filled and copper capped |
| Copper to routed edge | 0.30 mm target |
| Green mask web | 0.10 mm minimum |
| Mask opening to unrelated trace | 0.09 mm minimum |
| Copper to NPTH | 0.20 mm minimum |
| Final silkscreen | ≥1.0 mm text height and ≥0.15 mm line width |
| Silkscreen to pad/mask or board edge | 0.15 mm minimum |
| Printed silkscreen to printed silkscreen | 0.10 mm minimum |

The motherboard uses 0.15 mm traces and 0.45/0.20 mm vias where the new return
damping resistors need local escapes near J1, with nearby ground stitching
adjusted for those escapes. Default vias remain 0.60/0.30 mm. These mechanical
through vias retain 0.125 mm annular rings and 0.15 mm net clearance. JLC's
[published capabilities](https://jlcpcb.com/capabilities/pcb-capabilities)
list 0.20 mm as the preferred minimum via hole; the stated surcharge for that
hole size applies to lands below 0.45 mm. On the revised motherboard, nine
sites gained 0.100–0.250 mm of drill-to-opening clearance. At the tenth, the
drill still touches RN23.1's bottom mask and stencil openings. Specify **Epoxy
Filled & Capped** for the 0.20 mm through via on `MOD_c2h_clk` at KiCad
(109.425, 117.700) mm. The draft plated drill uses the (50, 50) mm auxiliary
origin and inverted Y, so the same via is **X59.425 Y−67.700 mm**. Identify
it by net and adjacent RN23.1 before specifying selective fill. Recalculate
the coordinates if CAM changes the origin. Obtain its inclusion on the production drawing. JLCPCB
accepts a list of via locations or diameters for filling.
See [JLCPCB via-covering instructions](https://jlcpcb.com/help/article/pcb-via-covering).

USB stays on F.Cu over In1.Cu. On 2026-10-26 the JLC calculator returned
0.1321 mm width / 0.1379 mm gap for **90 Ω nominal differential** on the final
JLC08161H-3313 eight-layer stackup. The saved **0.132 / 0.138 mm** geometry
preserves the existing centerlines. This calculation covers the uniform coupled
section. Select **90 Ω differential, ±10%** controlled impedance (81–99 Ω) and
check the named stackup on the production drawing. The calculator's 0.5% search
tolerance is not a manufacturing tolerance. See USB review.
Escape width is not an impedance prescription. No blanket bus matching rule is
imposed; use the complete link timing budget. The text/stroke and pad-to-silk
limits follow [JLCPCB capabilities](https://jlcpcb.com/capabilities/pcb-capabilities).
Project rules enforce 0.15 mm mask/edge clearance; a separate same-silk rule
allows 0.10 mm between printed outlines, without relaxing pad clearance.

### Routing practice

- Prefer horizontal, vertical and 45° traces. Keep short direct pad/via entries
  when adding a tiny jog would only complicate a local power or ground connection.
- Plan fanout, layer changes and corridors before routing a group. Carry related
  signals together with consistent spacing where practical; open the spacing
  when room permits. Do not extend parallel runs or squeeze buses together for
  appearance. Minimum DRC clearance is not a crosstalk target.
- Use direct paths with few bends and vias. Preserve return paths and clearance
  around switching nodes even when that requires a longer route. Review large
  detours against the actual obstacles, rather than shortening them blindly.
- Keep signals over continuous ground. Place nearby ground stitching at changes
  between reference planes, and inspect antipads and narrow ground necks after
  filling. A nearby via alone does not prove a good return path.
- Size power trunks, branches, pours and vias for their actual load, copper
  thickness, voltage drop and heating. Keep bypass and regulator loops short.
  Do not apply the full rail current to every sense or capacitor branch; inspect
  the narrowest part of the complete current path, including plane necks.
- Route clocks and constrained groups first. Length-match only where the complete
  link timing budget calls for it; keep USB width/gap and return checks separate
  from ordinary signal rules.

`tools/check_routing.py` inventories saved copper and flags geometry and simple
point-to-point detours for review. It complements native DRC and the dedicated
USB/connectivity checks; it does not certify current capacity, timing or signal
integrity. Review flags remain visible even when a deliberate exception is
documented. Refill, check connectivity/DRC, and inspect the affected layers after
each routing batch.

## BGA and USB footprints

The ECP5 uses the project footprint
`Waferspace:Lattice_caBGA-256_14x14mm_P0.8mm_Pad0.36mm_NSMD`: 256 NSMD pads at
0.8 mm pitch, **0.36 mm copper / 0.46 mm mask openings / 1:1 native paste**.
The copper diameter follows [Lattice FPGA-TN-02024, Table 3.2](https://www.latticesemi.com/view_document?document_id=671).
The +0.05 mm radial mask clearance follows [JLC guidance](https://jlcpcb.com/blog/basic-design-of-solder-mask),
leaving 0.1107 mm mask web to adjacent 0.45 mm via openings, above the 0.10 mm rule.
A dogbone offset 0.4 mm in each axis gives 0.1607 mm via-to-pad
copper clearance and 0.2857 mm drill-to-pad clearance. One 0.10 mm trace fits
between adjacent 0.45 mm via lands with 0.125 mm clearance per side; two do not.
The assigned map has 114 connected balls: 66 nonrail and 48 power/ground, with
no nonrail signals in the innermost three rings. The eight-layer module uses
mechanical through vias, with no blind/buried/laser vias. Local source escapes
span F.Cu, In2.Cu, In5.Cu and B.Cu; 48 rail balls have via access. See
layout status for final routing, native checks
and timing evidence. Escape geometry alone is not full-board qualification.

Use filled/capped BGA and bypass vias, including those sharing underside capacitor
lands. Ordinary mask plugging requires greater separation
from neighboring openings than this geometry provides. Keep unused BGA pads
and mask/paste openings; NC balls still solder to the board. Route the actual
pin map and preserve all 256 lands in production CAM.

Allow JLC's normal stencil optimization for the mixed BGA, fine-pitch connector
and 0402 assembly. Native paste is the design baseline; it does not prescribe
the production stencil thickness. JLC's generic 0.8 mm BGA rule uses 0.45 mm
apertures, so inspect the final stencil details with the production files.
Do not silently change copper or mask to match that paste rule, or request exact
paste replication without a process reason. [Stencil standard](https://jlcpcb.com/help/article/opening-process-standard-of-stencil).

Both USB ports use **HRO TYPE-C-31-M-12 / C165948** on
`Waferspace:USB_C_HRO_TYPE-C-31-M-12`. The local land pattern derives from the
selected HRO drawing, with 0.65 mm locating holes instead of 0.60 mm and a
0.20 mm outer GND-pad corner radius for nominal 0.2058 mm copper clearance.
The body is 8.94 × 7.35 × 3.26 mm; the old GCT model does not define this part.
The centered locator datum puts the mouth 0.085 mm inside each edge
(6.365 mm to board edge minus 6.28 mm to mouth). The 0.575 mm offset
from the recommended 5.79 mm PCB edge is a different measurement. The
[plug envelope](shared/references/mechanical/assembly-access.json) assumes
0.135 mm from the mouth to the overmold for a conservative clearance check.
The reference 6.51 mm exposed plug and 6.20 mm seating depth leave 0.225 mm
at the PCB nominally, but only 0.025 mm at 6.40 mm depth before placement
variation. Verify full insertion in both plug orientations on each board. Require
at least 0.05 mm overmold-to-board clearance after measurement uncertainty.
See [USB-IF Type-C Release 2.0, Figure 3-80](https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019_0.pdf#page=136).
Shell stakes extend 1.01 mm below the seating plane, short of the bottom of a
1.6 mm board. All four shell pads already have F.Paste openings in the library,
both boards and exported paste Gerbers. The HRO drawing supports reflow and the
exact JLC listing supports SMT assembly; retaining the through-hole shell anchors
does not require a separate special-part approval. Include the shell joints in
normal stencil/process review and keep JLC's aperture optimization enabled.
[HRO drawing](https://datasheet.lcsc.com/datasheet/pdf/9e56b777c022540fcce7c7f67825f55e.pdf?productCode=C165948) ·
[JLC listing](https://jlcpcb.com/partdetail/TYPEC31M12/C165948).

## Assembly and sourcing

Fit motherboard R67 with [UNI-ROYAL 0603WAF470JT5E, JLCPCB C23182](https://jlcpcb.com/partdetail/C23182),
the same 47 Ω ±1% 0603 part used at R78. Confirm allocation at ordering.
The reset study assumes at most 100 ppm/°C drift and the five-via route.
The previous 41.2 Ω value exceeded the overshoot screen on this shorter route
in the split-supply sensitivity check.

The module requires **double-sided Standard PCBA** for the FPGA and underside
J1/bypass capacitors. BGA X-ray is automatically added from the BOM and included
in the quote; check that line item. Keep the 60 × 60 mm finished outline;
provide removable rails/frame reaching at least 70 × 70 mm, routed tabs and
clearance for USB overhang. Prefer Standard PCBA for the motherboard too;
hand-fit Würth Pmod/HAT headers and NKK MSN22ANG03 switches after PCBA.
[Assembly capabilities](https://jlcpcb.com/capabilities/pcb-assembly-capabilities) ·
[Tooling guidance](https://jlcpcb.com/help/article/common-pcba-after-sales-issues-and-faq).

### Fiducials, handling and tooling

Both saved boards have three global fiducials on each assembled side: **1 mm
solid copper, 2 mm solder-mask opening, no paste or hole**, with 0.6 mm local
copper clearance. FID1–3 are on the front; FID4–6 repeat their positions on the
back. They are locked, board-only and excluded from BOM and placement files.
The retained layout has their reference text hidden. Verify fiducial geometry after placement changes.
Coordinates below are millimetres from the finished board's upper-left corner,
viewed from the front, with X right and Y down; they are not CPL coordinates.

| Board | FID1 / FID4 | FID2 / FID5 | FID3 / FID6 |
|---|---|---|---|
| Motherboard | 10.25, 5.5 | 91, 13 | 94, 89 |
| Module | 12, 13 | 47.5, 7.5 | 51, 53 |

Use **separate single-up Standard PCBA jobs**, three assembled boards each.
Request JLC CAM to add a removable routed frame with **5 mm rails outside a
2 mm separation gap**: proposed outer envelopes are **114 × 114 mm** for the
motherboard and **74 × 74 mm** for the module. The module must meet Standard
PCBA's 70 × 70 mm minimum in both dimensions; the default two rails alone do
not establish that. Keep the finished outlines and mounting holes unchanged.

Put three asymmetric **2 mm NPTH tooling holes** and three panel fiducials per
assembled side in the disposable rails. Panel fiducials use 1 mm copper / 2 mm
mask, with centers at least 3.85 mm from the outside panel edge. Do not drill
extra tooling holes in the finished boards. These dimensions follow JLC's
[process-edge guidance](https://jlcpcb.com/help/article/specifications-for-adding-process-edges-and-positioning-holes)
and [fiducial guidance](https://jlcpcb.com/help/article/how-to-add-edge-rails-fiducials-for-pcb-assembly-order).

The frame drawings generated by `make pcb-legacy-assembly` are dimensioned CAM briefs,
not production panel Gerbers. Review JLC's actual tab locations/strength,
transport orientation and tooling access on both sides in the normal production
files. Preserve rounded corners; use
routed separation rather than default V-cuts. Keep tabs away from USB bodies,
dense component edges and the motherboard's KR260 mating edge. The unmated USB
receptacles fit inside the proposed gaps; **depanelize before inserting USB
cables**. If testing while framed, CAM must add cable-access reliefs. Request
JLC's panel-removal service and finished-edge cleanup before shipment, avoiding
hand-snapping populated boards. Install the seven manual headers/switches after
depanelization. Final panel drawings and any local fiducials requested for the
0.4 mm connectors remain subject to JLC's assembly review.

### Preparing an assembly draft

Run `make pcb-legacy-assembly` in the repository root. Each board has fabrication and paste artwork, a BOM, and a CPL using the native drill/placement origin. Refer to the dimensioned frame proposals in the output. Seven manually installed motherboard headers and switches and the bare test pads stay off the assembly lists.

The BOM groups identical supplier codes, MPNs and footprints on each board.
Where design labels differ, the comment shows their shared nominal value.
Keep the exact selected MPN for voltage and tolerance. Verify every designator
remains selected after importing the BOM and CPL. [JLCPCB matching guidance](https://jlcpcb.com/help/article/common-bom-and-cpl-matching-issues-and-explanations).

Review JLCPCB's part matching and the top and bottom placement previews, the exact 70-position HCTL socket, through-hole USB stakes, BGA inspection, filled/capped vias, and the production panel CAM before releasing a job. Use the current order's material allocation for three sets. The historical price and stock observations cannot reserve inventory. See the fixed-socket sourcing register and the selected four precision dividers.
