# Building Shohin on GF180MCU

Run `make check-design` from the repository root to check a checkout against
the [manufacturing record](../../../releases/gf180mcu/README.md). This needs
only Python and Make. It verifies the [RTL sources](profile2-fp32/sources.json),
[physical inputs](profile2-fp32/config.json), carrier and FPGA profiles.

## Choose a layout

| Goal | Inputs beyond this checkout | Result |
| --- | --- | --- |
| [Explore a design](#explore-a-design) | Public process kit | New floorplan through global routing |
| [Inspect the submitted design](#inspect-the-submitted-design) | Process kit and private manufacturing bundle | Routed layout, extracted parasitics and GDS before ID insertion |
| [Rebuild the submitted route](#rebuild-the-submitted-route) | Same bundle including its routing checkpoint, process kit and OpenROAD 26Q4 | Reproduced route and timing |

For any of these tasks, enter the [physical shell](../../../nix/README.md)
with `nix develop`. Install the process kit with `make clone-pdk` once, or
point `PDK_ROOT` at the directory containing `gf180mcuD/`.

Use a fresh `PROFILE2_BUILD` directory for each run. The tools read the layout
from its `candidate/` subdirectory unless you set `PROFILE2_LAYOUT`.
`profile2` in build commands refers to the [matrix job format](../../../docs/spec/fp32-block-matmul.md).
The [build rules](targets.mk) use `P4` as the archive identifier for this layout.
If you have the bundle, set `RELEASE_ARCHIVE` to its root or use the
[default directory](../../../releases/gf180mcu/README.md#manufacturing-input).

### Explore a design

```sh
make build-profile2 PROFILE2_BUILD=build/asic/explore
```

LibreLane stops after global routing. A changed design needs its own
detailed routing, placement repairs and signoff. The route edits below
depend on exact cell names, locations and checkpoint hashes.

### Inspect the submitted design

```sh
export PROFILE2_BUILD=build/asic/replay
make restore-layout
make candidate-check
make signoff-profile2 check-half-rate
make review-gates verify-array
```

Restoration synthesizes the sources, checks the mapped netlist and restores
five routed files, extracted parasitics and the GDS. Use `make librelane-openroad`
or `make librelane-klayout` to view the layout. The
[bridge tests](../kr260-host/README.md#simulate-the-bridge) use local FPGA sources.

### Rebuild the submitted route

The [route edits](profile2-fp32/revise.py) and [filler placement](profile2-fp32/refill.py)
start from the ODB, DEF and SDC files in the bundle's `parent/` directory.
Only this step needs **OpenROAD 26Q4** to read the saved routing guides.
Point `P4_ROUTER_DIR` at the directory containing that executable if the
Makefile cannot find it. Keep the pinned toolchain for timing and layout checks.

```sh
export PROFILE2_BUILD=build/asic/rebuild
make asic
make backend-profile2
make verify-gds
```

`make asic` checks the five routed files before running timing. Use the same
build for [layout checks and independent extraction](../../../verification/physical/README.md).
The restored GDS alone lacks the intermediate reports required by `make verify-gds`.

## Physical review

Check [equivalence and gate simulations](../../../verification/README.md),
[supply margin](../../../verification/electrical/power/README.md) and
[host timing](../../../verification/boards/README.md#what-the-margins-mean).
Die timing excludes board propagation delay.

Install the [pinned precheck](../../../nix/README.md#pins-and-integration) in
`artifacts/precheck-1.8.3`. Use `make precheck-reviewed` only for the submitted
layout and its recorded bond-pad finding. For a different layout use
`make precheck-profile2` with a fresh `WS_OUT` directory. This requires zero
findings. Both commands use the assigned ID and leave the upload file untouched.
