# Run 2 CoB reference

The selected 1×0.5 wafer.space board and schematic come from revision `5cb466897372ac6c9df03142287858c1c8b1c9a7`. The manifest identifies both upstream files by path and SHA-256 and gives the origin of the Apache-licensed connector footprint. The PCB SHA-256 is `c3507da7e8d3a11dedd90dfe76a22be25fd35968575a52ee7a6b13b8373516fe`. [Upstream revision](https://github.com/wafer-space/chip-on-board-wire-bonded-pcbs/tree/5cb466897372ac6c9df03142287858c1c8b1c9a7/run-2/1x0p5-cob) · [Manifest](manifest.json)

The [saved geometry](cob-geometry.json) maps all 70 socket contacts to their bond pads. It records the input filename and digest. The manifest gives the path in the upstream repository.

Compared with revision `aaadc60ce24d95209dc50a1f335d8121dc738437`, one trace, `/bidir_30`, shortened by 0.232 mm. Return routes and contact assignments stayed the same.

From the repository root, run `python3 hardware/boards/tools/extract_cob_geometry.py --help` for the two PCB paths and revision arguments. Use KiCad’s Python environment for extraction. The [extractor](../../../tools/extract_cob_geometry.py) measures board trace centerlines and connectivity. Via vertical travel, bond wires and the mated connector require separate models.
