# Portable 3D models

These files support native KiCad previews and mechanical review. The
[manifest](manifest.json) records sources, dimensions, model type and hashes.
Project-local model links resolve through `${KIPRJMOD}/../shared/footprints/models/`
from either board project. Standard models use `${KICAD10_3DMODEL_DIR}`.
[Restore the two Würth STEP files](../../references/parts/README.md) before
checking populated assemblies. The same guide lists drawing sources and terms.

| Models | Type and limits |
|---|---|
| Würth HAT and Pmod headers | Optional unmodified manufacturer STEP files from library commit `ddb5a9e`. The attached transforms are part of the verified footprints. |
| TSSOP-20 | Unmodified generic MO-153 AC model © 2025 KiCad. Represents the buffer package class. The [STEP header](TSSOP-20_4.4x6.5mm_P0.65mm_KiCad_generic.step) contains its CC-BY-SA 4.0 notice and library exception. |
| SOT523 | Simplified Diodes dimensioned body and lead prisms, conservative 0.90 mm total height; lead bends and taper omitted. |
| NKK MSN22ANG03 | Nominal body, straight terminals and actuator in one end position; does not encode electrical state, swept clearance or manufacturing maxima. |
| Murata DFE201210U | Maximum 2.2×1.4×1.0 mm housing envelope; terminal and winding detail omitted. |
| Murata DFE322512F | Installed KiCad `Inductor_SMD.3dshapes/L_Wuerth_PMCI-322512.step`, unmodified representative nominal package with verified 3.22×2.50×1.20 mm bounds. Not exact Murata CAD or a maximum body envelope; courtyard covers Murata's 3.4×2.7 mm maximum body. |
| HCTL plug/socket | Nominal individual housing envelopes, without contacts or interlocking cavities. **They intentionally overlap when mated and cannot prove mating clearance.** The assembly study uses a combined mating envelope. |
| HRO TYPE-C-31-M-12 | Dimensioned 8.94×7.35×3.26 mm shell with 1.01 mm stakes; cavity, tongue, shell rounding and lead shapes are approximate. Not exact vendor CAD or a plug-mating model. |

[build_representative_models.py](build_representative_models.py), run with
FreeCAD's bundled Python, rebuilds the six simplified models and copies the
installed generic TSSOP into `build/boards/models/`. It copies and verifies the
two exact Würth files and metadata. Review the generated models before replacing
accepted library files; `--out` selects an explicit output directory. The
generator supports library-path overrides and does no CAD work when imported.
Custom component footprints carry their model links in the shared
library. Standard buffers and MOSFETs retain their normal footprint IDs with
board-level model overrides; an explicit library refresh can overwrite those
overrides, so recheck coverage afterward.

Bare test pads and mounting holes intentionally have no component-body STEP.
Support hardware belongs to the assembly study. These preview models do not
constitute fabrication or physical fit approval.
