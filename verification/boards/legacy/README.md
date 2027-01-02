# Single-supply test fixtures

**Never plug Shohin into this motherboard.** It joins VDD and DVDD and its R80 has a different function.

This fixture pairs with the [ECP5 prototype](../../../hardware/targets/ecp5-accelerator/README.md).
Use it to reproduce the [tied-supply package analysis](../../electrical/package/README.md)
or the timing tests that launch writes in two groups. The [Shohin carrier](../../../hardware/boards/shohin/README.md)
shares [extraction code](link) with these checks but has different wiring and timing.

`make pcb-fixtures` restores the KiCad designs to `build/boards/fixtures/` from
Git commit `a2ead43ae4b5fec66944528ecd454c12192cba16`. Your clone must contain
that commit. For the matching tools and ECP5 assembly instructions, open the
same commit in a separate checkout.

To generate `build/boards/geometry/native.json` for the timing tests, set
`KICAD_PYTHON` to KiCad 10’s Python interpreter and `KICAD_CLI` to its CLI.
Run from the repository root. Skip the first command if the fixtures already exist.

```sh
make pcb-fixtures
"$KICAD_PYTHON" -B verification/boards/legacy/link/extract.py --output build/boards/geometry
```
