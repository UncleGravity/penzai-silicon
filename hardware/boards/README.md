# Shohin carrier

The [P4 carrier](shohin/README.md) connects the KR260 to a single wafer.space chip-on-board module. Open [shohin.kicad_pro](shohin/shohin.kicad_pro) in KiCad 10. The project includes all schematics and local footprints. [Two optional STEP files](shared/references/parts/README.md) complete the 3D view.

**Check the module before mating.** J1.19 and J1.54 must be core supplies. The older three-core-contact module fits the socket but has a different bond map. Leave the CoB out during the first power tests.

[Power and startup](shohin/schematic.md) · [Header map and reset](shohin/host.md) · [Placement](shohin/placement.md) · [Assembly](shohin/assembly.md) · [Verification](../../verification/boards/README.md)

The [single-supply board](../../verification/boards/legacy/README.md) and [ECP5 daughterboard](../targets/ecp5-accelerator/README.md) are test fixtures. They are incompatible with P4.
