# Shohin carrier

The [carrier](shohin/README.md) connects the KR260 to one Shohin chip-on-board (CoB) module. Two regulators supply the core and I/O separately. Open [shohin.kicad_pro](shohin/shohin.kicad_pro) in KiCad 10. The project includes all schematics and local footprints. [Two optional STEP files](shared/references/parts/README.md) complete the 3D view.

**Check the [power contacts](shohin/README.md#where-the-power-goes) before inserting the module.** Five contacts supply the core, including J1.19 and J1.54, and three supply I/O. Modules with only three core contacts fit the socket but have an incompatible pinout. Leave the CoB out during the first power tests.

[Power and startup](shohin/schematic.md) · [Header map and reset](shohin/host.md) · [Placement](shohin/placement.md) · [Assembly](shohin/assembly.md) · [Verification](../../verification/boards/README.md)

The [single-supply board](../../verification/boards/legacy/README.md) is a test fixture for the [ECP5 daughterboard](../targets/ecp5-accelerator/README.md). Never use it to power Shohin or fit that daughterboard to the Shohin carrier.
