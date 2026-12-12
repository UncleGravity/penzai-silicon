# Working on Shohin

Run commands from the root of `penzai-silicon`. A normal checkout includes the chip design, the FPGA bridge and module, both KiCad boards, a Python reference model and tests. You can learn the architecture and change the logic without installing foundry tools.

## Pick a starting point

| Goal | Requirements | Command |
| --- | --- | --- |
| See one multiplication | Python 3.10+ | `python3 -m model.example` |
| Explore memory and arithmetic | A browser | Open [docs/viz/index.html](viz/index.html) locally |
| Compare the model and RTL | Nix with flakes enabled | `nix develop .#core --command make test-fp32` |
| Run the portable test suite | Same core shell | `nix develop .#core --command make test check-silu check-docs` |
| Run the host diagnostic on CPU and RTL | Compatible Penzai source | [Pair the hardware and runtime](#pair-the-hardware-and-runtime) |
| Turn RTL into a layout | Full [Nix environment](../nix/README.md) and the GF180 process design kit | [ASIC build guide](../hardware/targets/gf180-asic/README.md) |

Use `nix develop .#core` to stay in the digital design shell. Run `make help` for individual tasks. The [verification guide](../verification/README.md) explains when to use simulation, formal proofs or electrical analysis.

## Pair the hardware and runtime

[Penzai](https://github.com/UncleGravity/penzai) is a separate C++ project. Use a checkout with the ASIC runtime and V3 bridge. The [layout review](../releases/profile2-rev3-lean-2026-12-09/README.md) used Penzai commit `3eb6c0a5f793e982fabd90eebc1da6063ae7050f`. If your checkout lacks that integration, the standalone examples and core suite above still work.

Put the two directories next to each other as `penzai/` and `penzai-silicon/`. The diagnostic selects the current hardware checkout automatically. To use another runtime location, replace `../penzai` here.

```sh
nix develop .#core --command make check-silu-host silicon-test PENZAI="$PWD/../penzai"
```

Penzai locates a sibling named `penzai-silicon` automatically. The CMake example sets the path explicitly so you can also use it with a differently named checkout. From the Penzai directory, run

```sh
cmake -S . -B build/quick -DPENZAI_WITH_VERILATOR=ON \
  -DPENZAI_SANITIZERS=OFF -DPENZAI_WAFERSPACE_DIR="$PWD/../penzai-silicon"
cmake --build build/quick --target penzai_bench test_asic_wire --parallel 3
ctest --test-dir build/quick -R asic_wire --output-on-failure
./build/quick/penzai_bench --backend asic-sim --format q2 --m 1 --n 16 --k 64
```

The CMake option keeps its original spelling for compatibility. The Vivado bridge scripts use the same sibling layout in Penzai commit `ac67ccf`. Follow the [KR260 instructions](../hardware/targets/kr260-host/README.md) and [board precautions](../hardware/boards/bringup.md) before connecting hardware.

## What lives outside Git

- `artifacts/` holds local inputs. Install the pinned process kit with `make clone-pdk` in the full Nix shell. See [optional inputs](research-inputs.md) for CAD models and datasets. [Electrical studies](../verification/electrical/README.md) may also need device models, FPGA exports and archived layouts.
- `build/` holds generated output. Choose a fresh `PROFILE2_BUILD` for a new layout. The viewers prefer a saved `candidate` over `eco-final` and open the saved geometry even if you change the RTL. Back up unique measurements before pruning.
- [Release records](../releases/README.md) in Git identify the exact files used in reviewed runs. Their source hashes can refer to the original development history. Reproducing that exact route requires the matching archived inputs. A fresh build needs a new engineering review.
