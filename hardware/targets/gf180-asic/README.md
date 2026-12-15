# Building Shohin

The [source list](profile2-fp32/sources.json) and [configuration](profile2-fp32/config.json) define one 32-lane design. The engine in the source tree goes directly to synthesis. The project uses three core supply feeds, four SRAM banks and 13 gated datapath clocks.

## Choose a layout

Start at the repository root. `make check-design` compares the checkout with the [manufacturing record](../../../releases/gf180mcu/README.md). Use `make check-release` when the private archive is installed. Neither command modifies the archive.

To reproduce synthesis, enter the [full shell](../../../nix/README.md) with `nix develop`. Use `make clone-pdk` if the pinned PDK is missing. Choose a fresh output directory.

```sh
export PROFILE2_BUILD=build/asic/reproduction
make reproduce-synth
```

This compares the mapped netlist byte for byte. With the private release bundle available, use its saved route to check logical equivalence without routing again.

```sh
bundle=artifacts/releases/shohin-v2-gated-2026-12-14
make check-release
saved=$(mktemp -d)
tar -xzf "$bundle/selected-build.tar.gz" -C "$saved" ./refill
export PROFILE2_LAYOUT="$saved/refill"
python3 verification/physical/release.py --layout "$PROFILE2_LAYOUT"
make verify-equivalence
```

Use fresh synthesis for this comparison because the saved tool configuration embeds absolute paths. `GATE_NETLIST` defaults to the selected layout's powered netlist. The [verification guide](../../../verification/README.md) describes the powered tests. Export `PENZAI` if the runtime checkout is elsewhere.

## Generate a new route

Reserve at least 40 GiB of free scratch space. A new route needs its own review. Use a fresh shell or clear the saved layout override.

```sh
unset PROFILE2_LAYOUT
export PROFILE2_BUILD=build/asic/my-run
make asic
make check-half-rate
```

The [implementation flow](profile2-fp32/implement.py) runs LibreLane through global routing. [Detailed routing](profile2-fp32/route.py) sizes clock branches and repairs hold, fanout and antenna findings. Each of the [four site lists](profile2-fp32/implementation/route) checks its input DEF hash before applying edits. If a checkpoint differs, inspect that route and regenerate the affected repairs. [Filler placement](profile2-fp32/refill.py) verifies that splitting the capacitor cells leaves active geometry and connectivity unchanged.

The result is in `$PROFILE2_BUILD/candidate`. `make asic` includes the nine-corner timing, clock enable, fanout and pad checks. The slower check changes the clock waveform on the same extracted layout. Neither includes flight time through a new motherboard.

## Physical review

1. Run `make backend-profile2` to stream the routed design and apply seal ring and fill. The result is `$PROFILE2_BUILD/backend-final/final/gds/chip_top.gds`.
2. Run `make verify-gds` and review the [independent extraction](../../../verification/physical/README.md), power connectivity and warnings. For fill sensitivity use `python3 hardware/targets/gf180-asic/profile2-fp32/fill_timing.py --build "$PROFILE2_BUILD" --out build/verification/fill-review`.
3. Run the [gate and link checks](../../../verification/README.md) and [power study](../../../verification/electrical/power/README.md) with matching host, pad and board models.
4. Rehearse the official precheck with `make precheck-profile2 WS_OUT=build/verification/my-precheck`. The default ID is a placeholder. The stricter local guard reports the accepted stock-pad findings. Inspect the report hash before applying the documented exception.

The original build recipe is preserved at Git tag `shohin-candidate-2026-12-14`. Keep the archival inputs read-only. No command here submits a layout.
