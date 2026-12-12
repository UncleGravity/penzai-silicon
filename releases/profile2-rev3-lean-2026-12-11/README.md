# Lean · Profile 2 Rev 3 · Mask 05

**Ready for local handoff.** The owner confirmed manufacturing ID `G803TPU0` and accepted the stock bond-pad warnings documented below. The file is staged for wafer.space. Upload is pending.

## Submission file

| Field | Value |
| --- | --- |
| File (relative to the repository root) | `artifacts/releases/lean-18519922/submission/G803TPU0/chip_top.gds.gz` |
| Slot and top cell | `1x0p5`, chip-on-board, `chip_top` |
| Portal SHA-256 of the **uncompressed GDS** | `a5caec62ec4950936e26179ebb9bd301d9981ce44a9d25154f12b67804a0878b` |
| Local SHA-256 of the gzip file | `a8fd265e2281a10df646205016cae36ff272b0d84d6329180fcefba045e52647` |

The gzip contains the filled GDS used as input to the official precheck. The CoB flow stamps the assigned ID. The reference output contains the verified `G803TPU0` text and QR pattern on all five metals. Its hash is recorded separately in the [manifest](manifest.json). [CoB stamping and supported formats](https://github.com/wafer-space/gf180mcu-precheck/blob/1.8.3/README.md) · [Portal checksum instructions](https://github.com/wafer-space/platform.wafer.space/blob/683aa82e80117e0a814c5b9f6008bed216acfc64/wafer_space/templates/projects/project_file_submit_url.html#L61-L74)

![Mask 05 top metal](mask05.svg)

The lettering in [Angel Viera 2027](../../hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__logo/gds/angel-viera-2027.gds) uses grid-aligned 45° diagonals on all five metals. The five routed files and the RTL match the [base review](../profile2-rev3-lean-2026-12-09/README.md). A hierarchy comparison before and after fill found changes only in the logo cell.

## What the checks establish

- **Cell selection.** The [template 1.6.3 pins](../../nix/README.md#pins-and-integration) use the updated 3.3 V seven-track library. No newly excluded cells, including `dyn_dfxtp_2`, occur in the selected logic. The placed layout contains 541 antenna-repair diodes and three protection diodes placed explicitly. A fresh synthesis and the retained synthesis agreed at all 4,437 state bits and the SRAM interfaces.
- **Timing.** At 25 MHz all nine corners passed with at least +6.103 ns setup and +53.9 ps hold. Grounding the dummy metal in a separate sensitivity run left +6.042 ns and +49.1 ps. Hold still needs rechecking after any reroute.
- **Output loading.** The [library update](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/pull/12) specifies 5 ns at the external PAD. The [signoff check](../../verification/electrical/pads/README.md) preserves the 1.5 ns internal target. At 17.096 pF on return bit 7, the conservative estimate is 4.978 ns. It follows the slow-drive table across six loads. The routed pad selects fast drive. Its extracted transistor circuit reached 3.003 ns at this load and 3.373 ns at 20% extra load, where the conservative estimate rises to 5.419 ns. The reviewed load passes both checks. The extra 20% is a stress test. All 87 loaded cases completed. Two separate zero-load slow/hot diagnostic runs failed to converge.
- **System.** The [project status](../../docs/project-status.md) gives the link margins and required controlled reset. Five stock ngspice 47 package cases passed with the I/O ring between 3.124 and 3.550 V. These cover a read, reset assertion, release and two references. The distributed grid, SRAM waveform and full PCB sweeps come from the base review. No silicon measurements are available.

## Accepted bond-pad warnings

Stock precheck 1.8.3 completed all 17 stages on PDK `18519922` using the confirmed ID `G803TPU0`. KLayout DRC, antenna, density and zero-area checks each reported zero. The raw result of the project's stricter zero-finding guard remains a failure. The owner accepted only the following findings for the two layout hashes and the exact stock report identified in the [manifest](manifest.json).

Stock Magic emitted 28,419 overlapping `MSLOTMT.1` rectangles. They merge into 72 regions, one per stock bond pad. Every rectangle lies inside the original pad metal and the pad's slot exclusion. The raw reports before and after ID insertion are byte-identical. [GF180 slotting rule](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_6_3.html)

The engineering backend passed all 19 stages with the upstream Magic correction. The corrected rule cleared both layouts and still flagged a deliberately oversized bare plate. A changed layout, deck or marker report needs its own review. [Upstream rule correction](https://github.com/fossi-foundation/open-pdks/pull/600)

## Recheck the route

Use the [physical shell](../../nix/README.md) and a fresh directory. The saved engineering build is `build/asic/profile2-lean-18519922-mask05`, with reports under `build/verification/lean-18519922-mask05`. The local bundle `artifacts/releases/lean-18519922` preserves the sources and review evidence. Its original archive `masks-HOLD.tar.gz` contains the uncompressed submission input as `chip_top.gds` alongside the stamped reference. The base archive holds the route, host inputs and power study.

```sh
export PROFILE2_BUILD=build/asic/lean-recheck
base=artifacts/releases/lean-dec9
review=artifacts/releases/lean-18519922
(cd "$base" && shasum -a 256 -c SHA256SUMS)
(cd "$review" && shasum -a 256 -c SHA256SUMS)
python3 hardware/targets/gf180-asic/profile2-fp32/implement.py --configure-only --out "$PROFILE2_BUILD"
tar -xzf "$base/layout.tar.gz" -C "$PROFILE2_BUILD" \
    candidate/chip_top.def candidate/chip_top.odb candidate/chip_top.sdc \
    candidate/chip_top.nl.v candidate/chip_top.pnl.v
make signoff-profile2
make backend-profile2
```

The default backend uses the stock PDK. Inspect raw metrics before running [the physical checks](../../verification/physical/README.md). For the diagnostic comparison only, copy the GF180MCU-D directory to a separate PDK root, apply the archived `pr600-gf180mcuD.patch` with `patch -p1` in the copy’s `libs.tech/magic`, and run the backend on a fresh copy of the build with `PDK_ROOT` pointing to that root. Never apply this patch to the shuttle installation.
