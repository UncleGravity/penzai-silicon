# Shohin on GF180

This directory turns the [shared accelerator](../../ip/accelerator/README.md)
into a chip. Start with [chip_top.sv](rtl/chip_top.sv) to see how Shohin
connects to its I/O pads. The chip has 16 compute lanes, four SRAM banks
and three groups of registers whose clocks can pause to save power.
The host supplies a 25 MHz clock, high for 23 ns and low for 17 ns.

The [release record](../../../releases/profile2-rev3-lean-2026-12-11/README.md)
identifies the reviewed implementation as **Lean** and the artwork as
**Mask 05**. See [project status](../../../docs/project-status.md) for
the timing margins and the limits of the electrical simulations.

## Choose a layout

The default build directory for the V2 streamed engine is
`build/asic/shohin-v2`. Use a separate empty directory for each new run.
To reproduce a V1 review, use revision `d52d410` and its matching files.
The earlier ASIC and ECP5 timing results apply only to the RTL they tested.
The [V2 replay](../../../verification/benchmarks/systolic/paired/physical/CLOSURE.md#replay)
recreates the selected repair from its measured checkpoint.

The layout is the physical arrangement of cells and wires. The reviewed
GDS file includes [Angel Viera 2027](ip/gf180mcu_ws_ip__logo/gds/angel-viera-2027.gds)
in the upper-left logo slot. All other geometry, including metal fill,
matches the frozen Lean layout.

| Goal | Input |
| --- | --- |
| Inspect the reviewed layout | Use `build/asic/profile2-lean-18519922-mask05/candidate` or [restore the routed views](../../../releases/profile2-rev3-lean-2026-12-11/README.md#recheck-the-route). |
| Reproduce the reviewed repair | Follow the [checkpoint replay](../../../releases/profile2-rev3-lean-2026-12-09/README.md#reproduce-the-selected-route). The edits reference cells in that exact database. |
| Implement new RTL | Choose an unused `PROFILE2_BUILD` below. The initial repaired layout goes in `eco-final`. |

`PROFILE2_BUILD` selects a build directory. Within it the Make targets prefer
`candidate` when it exists, then `eco-final`. Set `PROFILE2_LAYOUT` to inspect a
specific intermediate directory. `make librelane-openroad` and
`make librelane-klayout` open saved files. Editing the design sources leaves
those files unchanged. Each [historical layout](../../../releases/README.md#historical-comparisons)
has its own verification results.

## Build from source

Run from the repository root in the [physical Nix shell](../../../nix/README.md).
Install the pinned process design kit (PDK) with `make clone-pdk` if needed.
Choose a fresh directory for each run.

```sh
export PROFILE2_BUILD=build/asic/my-run
make asic
make sim-gate
make signoff-profile2
```

The [implementation script](profile2-fp32/implement.py) stages the
[sources](profile2-fp32/sources.json) and [configuration](profile2-fp32/config.json),
enables `FP32_PHASE_GATES` and balances the clock tree. To compare against
the same design without clock gating, use
`implement.py --no-phase-gates --out <fresh-directory>`.

Review every new route. Run timing checks at all nine corners (combinations of
device and wire models). Check clock gating, the number of loads driven by
each pin (fanout), capacitance and transition times. The
[output check](../../../verification/electrical/pads/README.md) uses the
library's 5 ns transition limit for the eleven external returns and a
1.5 ns target internally. Review the [electrical simulations](../../../verification/electrical/README.md)
separately from the layout checks.

## Check the physical design

1. Run `make backend-profile2` on the selected layout and the resistance and capacitance extracted from its wiring. The filled layout is `$PROFILE2_BUILD/backend-final/final/gds/chip_top.gds`.
2. Run `make verify-gds` with a fresh `GDS_REVIEW` directory. The [physical guide](../../../verification/physical/README.md) explains the independent transistor and supply checks.
3. Use [gate and link verification](../../../verification/README.md) with the matching Penzai checkout. The [power procedure](../../../verification/electrical/power/lean.md) requires separate electrical inputs and calibrated drivers.
4. Rehearse the wafer.space precheck locally. The [precheck driver](profile2-fp32/precheck_guard.py) verifies the [tool and PDK revisions](../../../nix/README.md#pins-and-integration) and the shape of the ID stamp. The default ID is for rehearsal only. For a submission, set `WS_ID` to the assigned ID and verify the resulting file hash.

```sh
make precheck-profile2 WS_OUT=build/verification/my-precheck
```

### Optional fill sensitivity

After the backend, use KLayout Python and a fresh output directory.

```sh
python3 hardware/targets/gf180-asic/profile2-fp32/fill_timing.py \
  --build "$PROFILE2_BUILD" --out build/verification/fill-review
```

The script checks that the layout (DEF), routing database (ODB) and timing
constraints (SDC) match the backend run. In a temporary copy of the layout,
it grounds the dummy rectangles on Metal1–5 and compares timing at all nine
corners. Floating metal and electrical limits still need independent review.
