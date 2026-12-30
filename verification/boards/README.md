# Carrier verification

Run from the repository root. The [board](../../hardware/boards/shohin/README.md) is a lab prototype. Begin with dummy loads and check the [probe pairs](../../hardware/boards/shohin/assembly.md#hand-assembly-and-first-power). Keep power off while mating. Never use the historical single-supply carrier with P4.

| When | Command | What it establishes |
| --- | --- | --- |
| Fresh checkout | `make pcb-power pcb-link power-check` | Source hashes, DC budget, saved lane and rail limits. Python only. |
| After layout or schematic edits | `make pcb-check` | KiCad 10 ERC, BOM, 46 paths, refilled DRC and schematic parity, plus the two carrier screens. |
| Power changes | `make pcb-power-replay` | [Startup, fault, stop, retry and unplug](power/README.md) with NumPy and ngspice. |
| Host or scheduling changes | `make host-check pcb-workload` | Two bridge pin tests and a separate repeatable workload against the ASIC endpoint. Requires Icarus, Verilator, NumPy and C++. |
| Fabrication review | `make pcb-order` | Local KiCad 10.0.7 export, layer and drill hashes, placement, BOM and paste agreement. See [assembly options](../../hardware/boards/shohin/assembly.md). |
| Source parts | `make pcb-stock BOARDS=3` | Online lookup by public part number. Review any factory line that needs allocation confirmation. Stock can change before ordering. |

Set `KICAD_CLI` to the KiCad executable if needed. Results live in `build/boards/shohin/`. Some checks require a known failure to recur, including the high-temperature pulse test. The on-die [power study](../electrical/power/README.md), thermal measurements and actual hardware still matter.

## Manufacturing

Both order commands run `make pcb-dfm` on the [primary carrier](../../hardware/boards/shohin/README.md). Use KiCad 10.0.7 with its libraries and Shapely 2. The command refills a temporary board, checks ERC, DRC, schematic parity and the project rules, then plots fresh Gerbers and drills. It writes `build/boards/shohin/dfm.json`. A nonzero exit requires review even if a report from an earlier run exists.

- Each face needs 4 mm of copper clearance from every M3 hole center. This allows a 7 mm diameter support and 0.5 mm radial reserve. Keep nominal two-terminal resistor and capacitor bodies at least 2.5 mm from the routed edge.
- Check 16 hand-soldered ground pins on both planes for four 0.30 mm spokes. Flag a two-terminal passive with only one pad center inside a pour. This screens copper geometry. Solderability still depends on the paste and reflow profile.
- Check the six copper plots, the stack, same-net islands, narrow pockets, retraced tracks, via contacts, drill registration, 0.15 mm mask webs, stencil alignment and fitted parts. The 90 µm pocket screen is a review threshold. Inspect any flagged shape before changing copper.
- The strict check reports J2 because the generic USB symbol’s library filter expects “Receptacle” in the footprint name. Only that specific naming warning is accepted. New settings or plot formats require review.

For regression tests run `python3 -m unittest verification.boards.manufacturing.test_cam verification.boards.manufacturing.test_export`. The second suite exercises both order variants of the current carrier.

## What the margins mean

The [per-lane data](signal/margins.json) use the outer envelope of the 85 °C buffer screen. Each pin entry gives the physical and logical signal, then worst steady setup and hold in ns. [The audit](signal/screen.py) checks all 44 payload and handshake pins at each speed. Clock pulse width and reset are separate. At 25 MHz, the high pulse has 0.333 ns to spare and the low pulse has 0.451 ns. The 125 °C stress fails. The 35 immediate-sample misses during reset are covered only by the [controlled sequence](../../hardware/boards/shohin/host.md#link-timing).

The [workload replay](workload/replay.py) checks transmitted frames, returned bytes, clocks, stalls and toggling. Run `make pcb-workload CAPTURE=/path/to/capture` for a `shohin run --backend rtl` recording, or omit CAPTURE for a model-free stress test. The [U17 estimate](workload/returns.py) tests a hypothetical local feed and capacitor C78. It does not solve the whole board or predict supply peaks at the die. Compare the same charge pulses with ngspice using `python3 -B -m verification.boards.workload.replay --spice`.

## Reproducing the lab studies

A public checkout can check the saved margins. Repeating the simulations requires the private inputs listed below.

| Command | Inputs under `artifacts/` |
| --- | --- |
| `make pcb-link-replay` | `studies/shohin-link-2026-12-15`, `studies/shohin-p4-2026-12-15` and `boards/shohin/` including the reviewed FPGA bundle in `phase1/` and channel models in `review/signals/` |
| `make pcb-host-replay` | Same inputs plus `boards/shohin/ngspice-47-diagnostic` to rerun the host channel solver |
| `make pcb-fit` | [Mechanical inputs](../../docs/research-inputs.md#populated-pcb-fit), `studies/shohin-assembly-2026-12-15/fit/` and `boards/shohin/review/fit/` for the KiCad and FreeCAD assembly check |

The [signal replay](signal/replay.sh) checks both firmware profiles and combines the reviewed timing with the current copper. See the [firmware recipe](../../hardware/targets/kr260-host/shohin/export/README.md) to re-export the routed checkpoints. The [CAM manifest](manufacturing/reviewed.sha256) pins production plots independently. To rerun the die and package power windows, follow the separate [power replay](../electrical/power/README.md#replay).
