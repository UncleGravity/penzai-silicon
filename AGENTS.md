Run commands from the repository root. Use `nix develop .#core` for the runtime and digital tests or `nix develop .#accord` for Lean and RTL replay.

- Start with [the development guide](docs/workspace.md). Pick the smallest [relevant check](verification/README.md) while iterating. For runtime changes run `make test-runtime`. For scheduling or packing changes also run `make accord-quick`.
- For [experiments](docs/performance.md), run `nix develop .#core` and `make runtime`. Start from [the shape sweep](examples/measure.py) or [the tensor check](examples/padding.py). Keep model-specific search rules outside the runtime.
- Use `shohin.measure()` or `shohin bench matmul --backend rtl --batch -` for independent projections. Report endpoint cycles, sent and received bytes, workload and exclusions. Save measurement rows under `build/`.
- Validate promising changes with actual tensors via `shohin.project()` and an independent reference. Include partial panels, odd rows and single-row decode. For classifier recordings use [Accord](verification/accord/README.md#check-a-capture-from-python) and report skipped checks. Use `uv run --locked --extra export python -m build.probe` for an Accord script in `build/probe.py`.
- Keep the [reference](verification/reference/) independent of the [implementation](runtime/). Check `make check-design` after hardware changes. Preserve manufacturing records and source digests.
- Use `build/` for outputs and `artifacts/` for private inputs. Do not stage model weights, recordings, foundry files or captures.
- `ref` and `rtl` run locally. `chip` accesses real hardware and can reset the device. Read [bring-up](verification/silicon/README.md) first.
