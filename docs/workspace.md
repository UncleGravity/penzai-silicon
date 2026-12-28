# Working on Shohin

Run commands from the repository root. A normal checkout includes the chip design, the host runtime, the FPGA bridge, the P4 KiCad carrier, a Python reference model and tests. You can learn the architecture and change the logic without installing foundry tools.

## Pick a starting point

| Goal | Requirements | Command |
| --- | --- | --- |
| See one multiplication | Python 3.10+ | `python3 -m examples.matmul` |
| Explore memory and arithmetic | A browser | Open [docs/viz/index.html](viz/index.html) locally |
| Compare the model and RTL | Nix with flakes enabled | `nix develop .#core --command make test-fp32` |
| Run the portable test suite | Same core shell | `nix develop .#core --command make test` |
| Run the host diagnostic on CPU and RTL | Core shell | `make silicon-test` |
| [Explore shapes and formats](performance.md) | Core shell and built runtime | `python3 examples/padding.py` |
| Turn RTL into a layout | Full [Nix environment](../nix/README.md) and the GF180 process design kit | [ASIC build guide](../hardware/targets/gf180-asic/README.md) |

Use `nix develop .#core` to stay in the digital design shell. Run `make help` for individual tasks. The [verification guide](../verification/README.md) explains when to use simulation, formal proofs or electrical analysis.

## Build the runtime

```sh
nix develop .#core
make runtime
shohin info
shohin bench matmul --backend rtl --format q2 --m 1 --n 16 --k 64
```

The core and Accord shells put [cli/](../cli/) on PATH. Outside either shell, use `cli/shohin` or `cli/accord`. The [CLI guide](cli.md) covers model packages and remote runs. Add Lean with `nix develop .#accord` for [Accord](../verification/accord/README.md).

## Source map

| Directory | Responsibility |
| --- | --- |
| [runtime](../runtime/) | Model execution in Python, C++ tiling, packing, transports and optional ggml support |
| [hardware](../hardware/) | SystemVerilog, ASIC implementation, FPGA bridge and KiCad board |
| [verification](../verification/) | Independent [numerical reference](../verification/reference/), Accord, hardware tests and benchmarks |
| [examples](../examples/) | Runnable examples and a [20-candidate sweep](architecture-search.md) |
| [releases](../releases/) | Manufacturing identity and checksums |

For the physical link, follow the [KR260 instructions](../hardware/targets/kr260-host/README.md) and [board precautions](../hardware/boards/shohin/README.md).

## What lives outside Git

- `artifacts/` holds local inputs. Install the pinned process kit with `make clone-pdk` in the full Nix shell. See [optional inputs](research-inputs.md) for CAD models and datasets. [Electrical studies](../verification/electrical/README.md) may also need device models, FPGA exports and archived layouts.
- `build/` holds generated output. Choose a fresh `PROFILE2_BUILD` for a new layout. The viewers prefer a saved `candidate` over `eco-final` and open the saved geometry even if you change the RTL. Back up unique measurements before pruning.
- The [manufacturing record](../releases/gf180mcu/README.md) identifies the design inputs and evidence. A new route needs its own engineering review.
