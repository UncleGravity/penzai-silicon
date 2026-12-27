Run commands from the repository root. Use `nix develop .#core` for the runtime and digital tests or `nix develop .#accord` for Lean and RTL replay.

- Start with [the development guide](docs/workspace.md). Pick the smallest [relevant check](verification/README.md) while iterating. For runtime changes run `make test-runtime`. For scheduling or packing changes also run `make accord-quick`.
- Keep model-specific search rules outside the runtime. For [architecture sweeps](docs/architecture-search.md), use `shohin bench matmul --backend rtl --batch -` and report both cycles and wire bytes.
- Keep the [reference](verification/reference/) independent of the [implementation](runtime/). Check `make check-design` after hardware changes. Preserve manufacturing records and source digests.
- Use `build/` for outputs and `artifacts/` for private inputs. Do not stage model weights, recordings, foundry files or captures.
- `ref` and `rtl` run locally. `chip` accesses real hardware and can reset the device. Read [bring-up](verification/silicon/README.md) first.
