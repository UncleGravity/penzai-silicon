# Contributing to Shohin

Start with [one tile](docs/architecture.md) or [a model experiment](research/README.md).
Pick the smallest [test](verification/README.md) that exercises your change.
Use the [Accord shell](docs/workspace.md#build-the-runtime) for model and runtime work.

| Changing | Include in the change |
| --- | --- |
| Research | Keep model-specific code under `research/`. State the model, data split, decision rule, dimensions, measurement scope and exclusions. Check examples with `sh verification/quickstart.sh`. |
| Runtime | Run `make test-runtime`. For changes to scheduling or packing also run `make accord-quick`. |
| Arithmetic or commands | Update the [contract](docs/spec/fp32-block-matmul.md), reference model and RTL together. Include an example and check stalls, faults and reset. Check the matching runtime code with `make test-runtime accord-quick`. |
| Hardware integration | Keep process-specific cells in the target wrapper. Verify both the shared logic and the affected target. |
| Layout | Use a fresh run directory. Record inputs, commands, worst margins and exclusions in a new [review](releases/gf180mcu/README.md). Preserve earlier evidence. |
| Boards | Run the [KiCad checks](hardware/boards/README.md). Recheck mechanical fit and affected channels when changing components or geometry. |
| Documentation | Follow the [illustration guide](docs/visual-style.md) for figures. Run `make check-docs`. Use `make viz` to refresh the offline guide when its example, layout or review data changes. |

Before sending a change, run the portable suite from the repository root.

```sh
nix develop .#core --command make test
```

Describe the behavior you tested and any checks you could not run. Put instructions in the relevant guide and measurements in the corresponding review. Commit small fixtures and hashes. Keep personal data, large outputs and restricted inputs outside Git. Preserve [third-party notices](AUTHORS.md).
