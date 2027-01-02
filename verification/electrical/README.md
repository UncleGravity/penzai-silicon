# Electrical verification

The [submitted chip](../../releases/gf180mcu/README.md) uses separate core and I/O
supplies. Before fitting the module, check the [carrier pin map](../../hardware/boards/shohin/README.md)
for five core (VDD) and three I/O (DVDD) contacts. Keep the two supplies separate.

## What to run

Run from the repository root. The first three checks work from a public checkout. The two powered-gate replays also require the pinned PDK and [private study archives](power/README.md#replay).

| Command | What it checks |
| --- | --- |
| `make power-check` | Saved supply limits and solver errors against the released layout |
| `nix develop .#memory-link --command make electrical-power` | Small analytical, waveform and ngspice tests |
| `nix develop .#memory-link --command make pcb-power-replay` | [Carrier startup, faults and shutdown](../boards/power/README.md) |
| `nix develop --command make power-smoke` | The two limiting 25 MHz windows from powered gates |
| `nix develop --command make power-full` | All 26 selected cases, including deliberately overlapping transfers |

## When the board or model changes

- Check the [host wiring](../../hardware/boards/shohin/host.md), power sequencing and isolation with the new geometry.
- Check [supply margins](power/README.md) at the die, [SRAM operation](sram/README.md) at the lowest local voltage and [pad transitions](pads/README.md) with the actual loads.
- Use matching ASIC, FPGA and [carrier timing](../boards/README.md#what-the-margins-mean). The [package coupling study](package/README.md) uses a single-supply fixture. Its geometry and rail network differ from those of the Shohin carrier, so the results apply only to that fixture.
