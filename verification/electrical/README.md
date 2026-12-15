# Electrical verification

Start with the [released layout and board requirements](../../releases/gf180mcu/README.md). Shohin needs separate core and I/O supplies. The checked-in single-supply motherboard is a **simulation fixture only**. Its routes, loads and power network cannot qualify a replacement board.

## Quick checks

Run from the repository root. The first command reads saved simulation summaries using Python alone. The second adds short solver and waveform tests, including a small ngspice circuit.

```sh
python3 -B verification/electrical/power/screen.py
nix develop .#memory-link --command make electrical-power
```

Neither command reruns layout extraction or the full chip and package transient.

## When a board or model changes

| Question | Method |
| --- | --- |
| Are the right signals and supply domains connected? | Check the CoB bond map, [startup and isolation](startup/README.md), then simulate reset and clock stop. |
| Can the regulators and package handle real transfers? | [Power](power/README.md) covers split-rail tolerances, activity, local voltage, numerical checks and current paths. |
| Can the SRAM tolerate the lowest local supply? | [SRAM](sram/README.md) compares transistor-level reads and writes at the slow corner with a replay of the worst captured supply. |
| Do simultaneous outputs disturb a quiet input? | Use [pad transitions](pads/README.md) and [package models](package/README.md) to check local voltages, receiver crossings and device stress separately. |
| Does the host link meet its clock budget? | Re-extract the [actual channel](../../hardware/boards/sim/README.md) and run `make review-link` with matching FPGA and ASIC timing. |

Keep each set of board geometry, [layout hashes](../physical/README.md), electrical models and FPGA image together. Record the test conditions and failed cases. Passing a digital transfer does not waive a library limit or establish transient reliability.
