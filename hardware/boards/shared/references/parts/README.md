# Optional manufacturer files

You can open the schematics, inspect the layout and run electrical checks without these files. The two Würth headers need STEP files for a complete KiCad 3D view and `make pcb-legacy-fit`. The PDFs are for reference only.

## Restore the headers

1. Review the terms in the [Würth Elektronik library at the pinned revision](https://github.com/WurthElektronik/KiCad-Library/tree/ddb5a9ea669b907f009f764b245e39d32ac15bd1).
2. Save the [40-pin ribbon header](https://raw.githubusercontent.com/WurthElektronik/KiCad-Library/ddb5a9ea669b907f009f764b245e39d32ac15bd1/3dmodels/Connector_THT_Wurth.3dshapes/J_Wurth_WR-BHD_61204021621.step) and [12-pin Pmod header](https://raw.githubusercontent.com/WurthElektronik/KiCad-Library/ddb5a9ea669b907f009f764b245e39d32ac15bd1/3dmodels/Connector_THT_Wurth.3dshapes/J_Wurth_WR-PHD_61301221021.step) in one folder. Keep the original filenames.
3. Run this from the repository root, substituting your folder.

```sh
make pcb-models PCB_VENDOR_DIR=/path/to/vendor
```

The [local installer](../../../tools/restore_parts.py) checks the [SHA-256 manifest](manifest.json) before copying missing files into the [model directory](../../footprints/models/). It never downloads files or overwrites an existing copy. Run `make pcb-models` without arguments to verify the installed models. See [populated board fit](../../../../../docs/research-inputs.md#populated-pcb-fit) for the separate KR260 and chip-on-board inputs.

## Reference drawings

The manifest records the five drawing sources and the digest of the manufacturer's license PDF. For the HCTL plug and socket, use the **-02** drawings. The [Run 2 board](../cob/) defines the contact numbering. To restore all eight files, put the PDFs in the same folder under the filenames in the manifest and run `python3 hardware/boards/tools/restore_parts.py --all --from-dir /path/to/vendor`. A newer drawing may have a different hash. Review any revision before relying on it.

## Footprint credits

These two project footprints are modified for this board. The original library models are by Würth Elektronik eiSos GmbH & Co. KG.

- [61204021621](../../footprints/Waferspace.pretty/Wurth_61204021621_2x20_P2.54mm_Vertical.kicad_mod) uses the manufacturer's pad numbering and drill sizes with project-specific references and a local model link.
- [61301221021](../../footprints/Waferspace.pretty/Wurth_61301221021_2x06_P2.54mm_Horizontal_KR260.kicad_mod) uses KR260 mating-contact numbering and a local model link. Preserve the pin order when comparing it with the [original footprint](https://github.com/WurthElektronik/KiCad-Library/blob/ddb5a9ea669b907f009f764b245e39d32ac15bd1/footprints/Connector_THT_Wurth.pretty/J_Wurth_WR-PHD_61301221021.kicad_mod).

Three footprints adapt the [KiCad 10 footprint library](https://gitlab.com/kicad/libraries/kicad-footprints). The [USB4105](../../footprints/Waferspace.pretty/USB_C_GCT_USB4105_16P_Horizontal.kicad_mod) changes the outer ground pad corners. The [M2](../../footprints/Waferspace.pretty/MountingHole_2.2mm_M2_Courtyard6mm.kicad_mod) and [M3](../../footprints/Waferspace.pretty/MountingHole_3.2mm_M3_Courtyard7mm.kicad_mod) mounting holes add hardware courtyards on both sides. See the [KiCad library license](https://gitlab.com/kicad/libraries/kicad-footprints/-/blob/master/LICENSE.md).
