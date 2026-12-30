# Optional inputs

Keep private files at their own paths or in the ignored `artifacts/` directory. Write generated results to `build/`. The [digital tests](workspace.md) run without these inputs.

## Populated PCB fit

Restore the two Würth header models from the [part inventory](../hardware/boards/shared/references/parts/README.md). Install the [AMD KR260 A02 STEP](../hardware/boards/shared/references/mechanical/kr260-mechanics.json) at `artifacts/boards/KR260-A02.stp` and the [Run 2 half-slot native board](../hardware/boards/shared/references/cob/README.md) at `artifacts/boards/mezzanine-1x0p5.kicad_pcb`.

```sh
make pcb-models PCB_VENDOR_DIR=/path/to/downloaded/models
make pcb-fit
```

The full [P4 replay](../verification/boards/README.md#reproducing-the-lab-studies) requires macOS with KiCad 10, FreeCAD and the local fit archives. Results go to `build/boards/shohin/fit/`.

## Model experiments

The [research examples](../research/README.md) generate their own data.
Pass your own model packages and manifests directly to [the CLI](cli.md#evaluate-local-data).

| Reproduction | Inputs outside Git |
| --- | --- |
| [Conformer comparison](../research/speech/conformer/README.md#reproduce-the-study) | Five pinned packages and their synthetic evaluation recordings. Each command lists the subset it needs. |
| [Bonsai projections](../verification/benchmarks/bonsai/README.md) | GGUF and captured block inputs. The single-row and block replays require different tensors. |
| [Numerical comparisons](../verification/benchmarks/bonsai/README.md#check-accumulation-with-python) | Select binary or ternary GGUF files, or a FastConformer weight archive. |

## Hardware archives

Source tests and saved board limits are available without these archives.

- [ASIC reproduction](../hardware/targets/gf180-asic/README.md#choose-a-layout) uses a private manufacturing bundle. A new floorplan can start from source with the public process kit.
- [FPGA programming images](../hardware/targets/kr260-host/README.md#programming-images) use archived Vivado checkpoints. Source staging and digital bridge tests run independently.
- [Power replay](../verification/electrical/power/README.md) needs package, waveform and layout inputs. Use `make power-check` for the saved cases.
