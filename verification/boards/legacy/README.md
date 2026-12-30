# Single-supply test fixtures

**Never plug Shohin into this motherboard.** It joins VDD and DVDD and its R80 has a different function.

The fixture supports two-group timing and package controls and the [ECP5 prototype](../../../hardware/targets/ecp5-accelerator/README.md). P4 reuses timing-analysis routines from the [extraction library](link). Use `make pcb-fixtures` with full Git history to restore the old native boards to `build/boards/fixtures/` for those controls. For the complete historical design, tooling and ECP5 module assembly procedures, use a separate checkout of `a2ead43ae4b5fec66944528ecd454c12192cba16`. Keep those results separate from the [active carrier](../../../hardware/boards/shohin/README.md).

For archived timing tests that need `build/boards/geometry/native.json`, run this once from the repository root with KiCad 10's Python interpreter and `KICAD_CLI` set to the matching executable. Skip the first line if the fixtures are already restored.

```sh
make pcb-fixtures
"$KICAD_PYTHON" -B verification/boards/legacy/link/extract.py --output build/boards/geometry
```
