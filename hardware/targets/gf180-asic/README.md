# Building Shohin

Use the [physical Nix shell](../../../nix/README.md) from the repository root. Install the pinned process kit with `make clone-pdk` or set `PDK_ROOT` to its parent directory. The [source list](profile2-fp32/sources.json) pairs the shared accelerator with the P4 pad wrapper and gated [configuration](profile2-fp32/config.json).

## Choose a layout

`make check-design` works with the public checkout alone. Full reproduction requires the private [manufacturing bundle](../../../releases/gf180mcu/README.md). Set `RELEASE_ARCHIVE` to its directory if it lives elsewhere. Use a fresh output directory for each run.

```sh
export PROFILE2_BUILD=build/asic/replay
make restore-layout
make candidate-check
make signoff-profile2 check-half-rate
make review-gates verify-array
```

Restoration synthesizes the current sources, verifies the mapped netlist and restores the five routed views, extracted parasitics and pre-stamp GDS. It avoids stale absolute paths in archived tool configurations. The viewers open `$PROFILE2_BUILD/candidate`. Bridge checks also need the [paired runtime](../../../docs/workspace.md#pair-the-hardware-and-runtime).

## Generate a new route

The saved guide database requires **OpenROAD 26Q4** for routing and refill. LibreLane’s `lln-26.4.post5` reads the final layout and passes timing but rejects the parent guide for `net13`. The make target selects the exact cached Apple Silicon build when present. Otherwise set `P4_ROUTER_DIR` to a directory containing the 26Q4 `openroad` executable. Restoring a layout and running the normal verification suite need only the pinned shell.

Run `make asic PROFILE2_BUILD=build/asic/rebuild` to repeat the [layout-specific edits](profile2-fp32/revise.py) and [filler placement](profile2-fp32/refill.py) from the checked parent ODB, DEF and SDC. These edits rely on fixed instance names, positions and a precise input hash. The flow checks all five routed outputs before running timing. Recheck equivalence and the full physical flow before accepting any regenerated layout.

For a different design, `make build-profile2 PROFILE2_BUILD=build/asic/explore` runs LibreLane through global routing only. Plan new placement and route repairs for the new geometry.

## Physical review

1. For a newly routed design, run `make backend-profile2` to stream and fill it. Use `make verify-gds` with the completed backend reports for [independent extraction](../../../verification/physical/README.md). The compact restored route contains the final GDS and omits the intermediate backend run.
2. Check [gate behavior](../../../verification/README.md), [supply margin](../../../verification/electrical/power/README.md) and host timing against the matching carrier. Die timing alone excludes board flight time.
3. With the pinned precheck in `artifacts/precheck-1.8.3`, run `make precheck-reviewed` for the frozen layout. For a new layout run `make precheck-profile2` with a fresh `WS_OUT`. The latter requires zero findings. Both use the assigned ID and leave the upload file untouched.
