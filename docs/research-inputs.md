# Optional inputs

The [digital tests](workspace.md) run without these files. Keep models, recordings, CAD downloads and archived runs under the ignored `artifacts/` directory. Write scratch results to `build/`.

## Populated PCB fit

Restore the two Würth header models from the [part inventory](../hardware/boards/shared/references/parts/README.md). Install the [AMD KR260 A02 STEP](../hardware/boards/shared/references/mechanical/kr260-mechanics.json) at `artifacts/boards/KR260-A02.stp` and the [Run 2 half-slot native board](../hardware/boards/shared/references/cob/README.md) at `artifacts/boards/mezzanine-1x0p5.kicad_pcb`.

```sh
make pcb-models PCB_VENDOR_DIR=/path/to/downloaded/models
make pcb-fit
```

The full [P4 replay](../verification/boards/README.md#reproducing-the-lab-studies) requires macOS with KiCad 10, FreeCAD and the local fit archives. Results go to `build/boards/shohin/fit/`.

## Model experiments

- **Speech classification.** The [audio benchmark](../verification/benchmarks/audio_intent/README.md) runs a teacher and a partially ternarized model on the same WAVs. CPU inference needs separate model packages under `artifacts/ml/runs/car-task-v2/packages/`. The standard comparisons also need recordings under `artifacts/ml/datasets/fish-intent/`. Keep the source manifests and dataset licenses with the audio.
- **Bonsai.** The [projection replay](../verification/benchmarks/bonsai/rtl.py) and [model comparisons](../verification/benchmarks/validate_fp32_models.py) use captured tensors. The reference study covers 1, 8 and 16 positions in `artifacts/ml/runs/bonsai-block-20261118/`. For a new capture, supply the Penzai checkout, `models/Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf` and matching Prism sources and library via `--prism-source` and `--prism-lib`. The capture's `reference/replay.json` records hashes.

Neither experiment is required to reproduce the [worked example](architecture.md).
