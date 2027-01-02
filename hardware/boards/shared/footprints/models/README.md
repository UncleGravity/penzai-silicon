# Portable 3D models

These files support native KiCad previews and mechanical review. The
[manifest](manifest.json) records sources, dimensions, model type and hashes.
Project-local model links resolve through `${KIPRJMOD}/../shared/footprints/models/`
from the carrier project. Standard models use `${KICAD10_3DMODEL_DIR}`.
[Restore the two Würth STEP files](../../references/parts/README.md) before
checking populated assemblies. The same guide lists drawing sources and terms.

| Models | Type and limits |
|---|---|
| Würth HAT and Pmod headers | Optional unmodified manufacturer STEP files from library commit `ddb5a9e`. The attached transforms are part of the verified footprints. |
| HCTL plug/socket | Nominal individual housing envelopes, without contacts or interlocking cavities. **They intentionally overlap when mated and cannot prove mating clearance.** The assembly study uses a combined mating envelope. |
| HRO TYPE-C-31-M-12 | Dimensioned 8.94×7.35×3.26 mm shell with 1.01 mm stakes. Cavity, tongue, shell rounding and lead shapes are approximate. Do not use this envelope to check plug mating. |

[build_representative_models.py](build_representative_models.py) uses FreeCAD's
Python to regenerate the three housing models in `build/boards/models/`.
It verifies and copies both installed Würth models alongside them. Check
the generated bodies before changing any model used by the assembly study.

Bare test pads and mounting holes intentionally have no component-body STEP.
Support hardware belongs to the assembly study. These preview models do not
constitute fabrication or physical fit approval.
