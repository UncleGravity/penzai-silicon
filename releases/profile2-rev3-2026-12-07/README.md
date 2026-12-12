# Profile 2 Rev 3 engineering review · 7 December 2026

**Hold for electrical review.** This is a reproducible candidate for analysis. No shuttle ID has been assigned here. See the [current results](../../docs/project-status.md) before using any physical file.

The [review manifest](manifest.json) records the exact layout, tools, RTL and board hashes, timing results, unresolved limits and local evidence digests. Its precheck hash is for a placeholder rehearsal only.

## Identity

The reviewed source uses 16 lanes, phase gating, single-load ingress, 16 KiB of OCD SRAM and a 25 MHz clock with 23 ns high time. The return byte actively drives zero in powered reset. The matching Penzai revision uses the same SiLU coefficient and the polling bridge. A future array must isolate the return drivers of unselected chips.

The local build is `build/asic/profile2-dec7-b`. Only `candidate` is selected. [Physical hashes](views.json) identify all five views at the first full repair pass, the intermediate checkpoint and the selected output. The automated second broad reroute was stopped after the local repair succeeded. It contributes no evidence to this candidate.

## Reproduce the local routing changes

Cell names and coordinates in [repair.tcl](repair.tcl) apply only to this database. Start with the saved first-pass files. The [driver](replay.py) checks all input hashes, runs two incremental eight-thread OpenROAD passes, and checks every intermediate and final file. The first pass deliberately leaves two antenna nets for the second pass. Re-run the independent native checks on the final database.

```sh
nix develop
export PROFILE2_BUILD=build/asic/profile2-dec7-b
python3 releases/profile2-rev3-2026-12-07/replay.py \
  --build "$PROFILE2_BUILD" --input "$PROFILE2_BUILD/control1" \
  --out build/verification/local-reproduction
```

The archived timing constraints include the date of the original export. An independent synthesis run can produce a different database. Use the [normal flow](../../hardware/targets/gf180-asic/README.md) and review its own violations in that case. Never force the recorded edits onto it.

## Recheck a selected layout

Use new evidence directories and the matching external models. The [workspace](../../docs/workspace.md) describes the toolchain. The [verification guide](../../verification/README.md) lists the independent commands. `make signoff-profile2` must continue to fail when a physical limit is exceeded. Keep its reports alongside every other result, including the diagnostic output-pad comparison.

1. Run `make check formal check-silu-host silicon-test`, then `make review-gates` with the matching Penzai tree. Use `make sim-array` for the separate 2, 4 and 8 slot RTL rehearsal. This review also exercised powered four- and eight-chip netlists. For each additional count `n`, run `python3 verification/sim/run_fp32_chip.py --netlist "$PROFILE2_BUILD/candidate/chip_top.pnl.v" --array "$n" --output "$REVIEW_OUT/gates/fp32-rev3-gate-array$n"` after setting the common output directory.
2. Run `make signoff-profile2`, `make backend-profile2`, `make verify-gds` and `make precheck-profile2` as separate checks. Follow the [physical review](../../verification/physical/README.md) for the supplemental extraction and placeholder ID.
3. Run the [electrical studies](../../verification/electrical/README.md), `make pcb-baseline pcb-routing pcb-sim` and the [reset channel](../../hardware/boards/sim/README.md). Provide `BRIDGE_ROUTE`, `STOP_REPORTS` and a common `REVIEW_OUT` for gates, physical reports and `make review-link`.
4. Run `make candidate-check` on those live paths. It validates the reported hashes and timing coverage. Review power, package, startup, independent extraction and the exact shuttle export separately. The command cannot authorize manufacturing.

## Local archive

The private archive under `artifacts/releases/rev3-dec7` contains reviewed inputs, source snapshots, the first-pass and selected physical views, and compact evidence. Verify `SHA256SUMS` from the archive root before restoring it. The host export is checked against Penzai sources. The reset utilities are checked before import. The November 27 reference inputs remain a separate, pinned dependency. The original workspace is backed up in `artifacts/releases/pre-refactor-dec7`. Keep proprietary or redistribution-restricted inputs out of public Git.
