# wafer.space chip-on-board reference

The [wafer.space Run 2 board](https://github.com/wafer-space/chip-on-board-wire-bonded-pcbs/tree/5cb466897372ac6c9df03142287858c1c8b1c9a7/run-2/1x0p5-cob) carries the 1 × 0.5 slot die. The [manifest](manifest.json) records the exact PCB and schematic paths, SHA-256 hashes and source of the Apache-licensed connector footprint.

The [geometry](cob-geometry.json) maps all 70 socket contacts to their bond pads. For the core and I/O voltage assignments, see the [carrier pinout](../../../shohin/README.md#where-the-power-goes).

Use revision `aaadc60ce24d95209dc50a1f335d8121dc738437` as the reference input for the extraction. Contact assignments and return routes match. The only length change is a 0.232 mm reduction on `/bidir_30`.

From the repository root, run `python3 hardware/boards/tools/extract_cob_geometry.py --help` for the two PCB paths and revision arguments. Use KiCad’s Python environment for extraction. The [extractor](../../../tools/extract_cob_geometry.py) measures board trace centerlines and connectivity. Via vertical travel, bond wires and the mated connector require separate models.
