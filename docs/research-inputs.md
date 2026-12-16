# Optional inputs

The [digital tests](workspace.md) run without these files. Keep models, recordings, CAD downloads and archived runs under the ignored `artifacts/` directory. Write scratch results to `build/`.

## Populated PCB fit

The [board guide](../hardware/boards/README.md) distinguishes the P4 carrier from the legacy board pair. These fit tests apply to the legacy pair only. Restore the two optional connector models using the [part inventory](../hardware/boards/shared/references/parts/README.md) before running the populated fit checks.

```sh
make pcb-models PCB_VENDOR_DIR=/path/to/downloaded/models
make pcb-legacy-fit
make pcb-legacy-fit-cob
```

The fit checks verify the source geometry against tracked hashes and write to `build/boards/mechanical/`.

| Source | Default path | Override |
| --- | --- | --- |
| [AMD KR260 A02](../hardware/boards/shared/references/mechanical/kr260-mechanics.json) | `artifacts/boards/KR260-A02.stp` | `KR260_STEP` or `KR260_STEP_ARCHIVE` for the XTP744 ZIP |
| [wafer.space Run 2 carrier](../hardware/boards/shared/references/cob/manifest.json) | `artifacts/boards/mezzanine-1x0p5.kicad_pcb` | `COB_PCB` |

## Model experiments

- **Speech classification.** The [audio benchmark](../verification/benchmarks/audio_intent/README.md) runs a teacher and a partially ternarized model on the same WAVs. CPU inference needs separate model packages under `artifacts/ml/runs/car-task-v2/packages/`. The standard comparisons also need recordings under `artifacts/ml/datasets/fish-intent/`. Keep the source manifests and dataset licenses with the audio.
- **Bonsai.** The [projection replay](../verification/benchmarks/run_fp32_bonsai_rtl.py) and [model comparisons](../verification/benchmarks/validate_fp32_models.py) use captured tensors. The reference study covers 1, 8 and 16 positions in `artifacts/ml/runs/bonsai-block-20261118/`. For a new capture, supply the Penzai checkout, `models/Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf` and matching Prism sources and library via `--prism-source` and `--prism-lib`. The capture's `reference/replay.json` records hashes.

Neither experiment is required to reproduce the [worked example](architecture.md).
