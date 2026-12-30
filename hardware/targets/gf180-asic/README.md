# Building Shohin on GF180MCU

The [source list](profile2-fp32/sources.json) pairs the accelerator with the P4 pad wrapper and gated [configuration](profile2-fp32/config.json). From the repository root, run **`make check-design`** to compare these inputs, the carrier and the FPGA profiles with their recorded hashes. This needs only the public checkout and Python.

## Choose a layout

| Goal | Inputs | Result |
| --- | --- | --- |
| Explore a design | Checkout, [physical Nix shell](../../../nix/README.md) and pinned PDK | New layout through global routing |
| Inspect the submitted design | Same tools plus the private [manufacturing bundle](../../../releases/gf180mcu/README.md) | Checked routed views, parasitics and pre-stamp GDS |
| Rebuild the submitted route | Same tools, private parent checkpoint and OpenROAD 26Q4 | Recreated route and extracted timing |

For all three, enter `nix develop` and run `make clone-pdk` once, or set `PDK_ROOT` to the directory containing `gf180mcuD/`. Use a fresh `PROFILE2_BUILD` for each run. Leave `PROFILE2_LAYOUT` unset to select that build’s `candidate/`. Set `RELEASE_ARCHIVE` if the bundle lives outside its [default directory](../../../releases/gf180mcu/README.md#manufacturing-input).

### Explore a design

```sh
make build-profile2 PROFILE2_BUILD=build/asic/explore
```

LibreLane stops after global routing. A changed design needs its own detailed routing, placement repairs and signoff. The P4 repairs depend on exact cell names, positions and checkpoint hashes.

### Inspect the submitted design

```sh
export PROFILE2_BUILD=build/asic/replay
make restore-layout
make candidate-check
make signoff-profile2 check-half-rate
make review-gates verify-array
```

Restoration synthesizes the source, checks the mapped netlist and restores five routed views, extracted parasitics and pre-stamp GDS. Use `make librelane-openroad` or `make librelane-klayout` to inspect the saved layout. The [bridge tests](../kr260-host/README.md#simulate-the-bridge) use local FPGA sources.

## Generate a new route

To repeat the P4 [route edits](profile2-fp32/revise.py) and [filler placement](profile2-fp32/refill.py), supply the released ODB, DEF and SDC in the archive’s `parent/` directory. The saved guide database needs **OpenROAD 26Q4**. Set `P4_ROUTER_DIR` to the directory containing that executable unless the Makefile finds the cached Apple Silicon build. The pinned LibreLane version can read the final layout and check timing but rejects the parent guide for `net13`.

```sh
export PROFILE2_BUILD=build/asic/rebuild
make asic
make backend-profile2
make verify-gds
```

`make asic` checks all five routed outputs before running timing. Keep the same build selected for the [backend and independent extraction](../../../verification/physical/README.md). The compact restored layout already includes GDS but lacks the intermediate backend reports required by `make verify-gds`.

## Physical review

Recheck [equivalence and powered gates](../../../verification/README.md), [supply margin](../../../verification/electrical/power/README.md) and host timing with the matching carrier. Die timing excludes board flight time.

Install the [pinned precheck](../../../nix/README.md#pins-and-integration) in `artifacts/precheck-1.8.3`. Use `make precheck-reviewed` only for the exact submitted layout and its recorded bond-pad finding. Use `make precheck-profile2` with a fresh `WS_OUT` for a new layout. This requires zero findings. Both commands use the assigned ID and leave the upload file untouched.
