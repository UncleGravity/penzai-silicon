# Electrical verification

Start with the [layout](../../releases/gf180mcu/README.md) and its [five-VDD, three-DVDD carrier](../../hardware/boards/shohin/README.md). Check the CoB bond map before applying power. The legacy single-supply fixture connects these two rails together.

## What to run

Run from the repository root. Use the short checks for normal changes and the [power replay](power/README.md) to reproduce the selected electrical cases.

| Command | Question |
| --- | --- |
| `make power-check` | Do the saved voltages and solver errors still pass the expected checks for this layout? |
| `nix develop .#memory-link --command make electrical-power` | Do the small analytical, waveform and ngspice tests also pass? |
| `nix develop --command make power-smoke` | Can we reproduce the two limiting 25 MHz windows from the powered gates? |
| `nix develop --command make power-full` | Can we reproduce all 26 selected windows and corners, including the overlap controls? |
| `make pcb-power-replay` | How does the [board](../../hardware/boards/shohin/README.md) start up? |

The two gate replays need private inputs. The other power commands can run without the private studies. Board startup and die switching test different parts of the supply path.

## When the board or model changes

- Check the [host wiring](../../hardware/boards/shohin/host.md), [split-rail sequencing and isolation](../boards/power/README.md) with the new geometry, then test each power sequence.
- Check [supply margins](power/README.md) at the die, [SRAM reads and writes](sram/README.md) at the lowest local voltage, and [pad transitions](pads/README.md) and [coupling](package/README.md) at the receivers.
- Use the matching layout, channel and FPGA timing to check the link. Keep legacy fixture results separate from measurements of the active board.
