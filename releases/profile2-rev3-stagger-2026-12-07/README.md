# Staggered return byte · Profile 2 Rev 3 · 7 December 2026

**Engineering hold.** This is the historical staggered comparison. The [current decision](../../docs/project-status.md) covers the newer Lean layout. The [prior route](../profile2-rev3-2026-12-07/README.md) is the simultaneous-switching control. Neither layout has a final shuttle ID.

## What changed

Four delay cells on each of return bits 0, 4, 5 and 6 spread the output current over two groups. The 16 cells are explicit in the ASIC RTL under `ASIC_RETURN_STAGGER`. The [route repair](../../hardware/targets/gf180-asic/profile2-fp32/implementation/return_stagger.tcl) restores a BUFF_8 driver after each chain and puts it near the pad. The design adds no sequential state, ISA change or extra transfer cycle. Each chip in an array still requires its own receiver or an external selector.

The link review preserves the raw setup and hold results. The controlled-reset check separately identifies reset-only setup paths from the actual launch registers and physical chains. It requires the [release proof](../../verification/formal/return_release.sv), routed assertion and release timing, and the FPGA's four reset and four settling clocks. Keep the FPGA sampling phase unchanged. A functional proof about sampled values cannot clear the analog reset waveform.

## Reproduce the route repairs

Start with the original first-pass database and locked toolchain. The [driver](replay.py) checks [all five input hashes](views.json), runs [three eight-thread OpenROAD passes](repair.tcl), and checks each intermediate and final result. Only the first intermediate pass expects six antenna nets. The selected candidate must have zero.

```sh
nix develop
export PROFILE2_BUILD=build/asic/profile2-stagger-dec7
python3 releases/profile2-rev3-stagger-2026-12-07/replay.py \
  --build "$PROFILE2_BUILD" --input "$PROFILE2_BUILD/eco-final" \
  --out build/verification/stagger-reproduction
```

A fresh synthesis may assign different instance names and placements. Use a new build directory for it. Inspect its own violations before selecting repairs. Preserve the saved candidate for comparison.

## Recheck

Use the [verification commands](../../verification/README.md) with the same extracted layout, matching Penzai polling bridge and a fresh evidence directory. Run `make review-gates` before `make review-link`. Keep the raw failures from `make signoff-profile2` and `make candidate-check`. Neither successful mask checks nor a clean active timing report clears an electrical limit.

The local evidence root is `build/verification/stagger-harden-dec7`. Its electrical runner uses the actual fast-corner pad launch times without adding any artificial delay. It binds the gate traces, three extracted RC views, board inputs and package model to this route. The loaded pad replay uses measured input slopes and a second sample at the Liberty boundary for slopes faster than the first table entry. A missing Liberty interpolation remains visible.

## Electrical review

The [manifest](manifest.json) binds the selected source and physical views to the local reports. All 28 completed package cases stayed within 3.0–3.63 V on the I/O rail and within 300 mV of the local rails on the monitored inputs. Count **27 cases plus one provisional result** when judging the change.

At low supply with D31 high, the status transition completed twice with stock ngspice 47 at 6 ps. The two runs had identical voltage extrema. The 12, 8, 7, 5 and 4 ps attempts all stopped around 49.553 ns. Two ideal input ramp endpoints are only 23 fs apart there. This is a possible numerical sensitivity. It does not establish a cause. Trap integration, tighter tolerances, extra flat-segment breakpoints and a separate diagnostic solver did not produce independent confirmation. A slow first-order diagnostic was stopped before the transition. Keep the status case open. Only complete stock waveforms contribute reported voltages. The local record is `refine/review.json`.

For high-source readback, the distributed model applies measured I/O currents to a grid that includes the separate logic and memory loads. It omits voltage feedback into the I/O model. The pulsed variant solves the nonlinear pad circuit with a single core capacitor and time-dependent aggregate current. It omits the distributed grid and per-bank prior state. The latter exceeded 3.6 V for about 4.61 ns over 61 ns. The largest modeled thin- and thick-device gate differences were 3.656 V and 4.428 V across the matrix. Device lifetime was outside this review. Keep both readback results until a better coupled model or measurement resolves the difference.

The first metal resistance graph includes shortcuts through merged terminals. Its abstract peak reached 138% of the 85 °C limit. Integrating signed currents across the drawn rows and checking the actual GDS gave 84% at the worst cross-section. Upper-metal and via screens reached 43% and 27% respectively. See the [current-density method](../../verification/electrical/power/README.md#current-density).

The private local archive under `artifacts/releases/stagger-dec7` keeps source snapshots, replay inputs, filled pre-ID stream and selected evidence. Its checksums cover these files. The previous review retains the external input bundle. Neither archive is a manufacturing package.
