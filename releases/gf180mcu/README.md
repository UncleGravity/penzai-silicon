# Shohin on GF180MCU

Use **P4** with the [P4 carrier](../../hardware/boards/shohin/README.md) and [four-group KR260 bridge](../../hardware/targets/kr260-host/README.md). The power pinout differs from the three-pair module even though the connector fits. Identify the submitted layout by its [SHA-256 digest](manifest.json). The manufacturing ID alone cannot distinguish layout revisions.

## Manufacturing input

| Field | Value |
| --- | --- |
| Manufacturing ID | `G803TPU0` |
| Top, slot, packaging | `chip_top`, `1x0p5`, CoB |
| Submitted file (private archive) | `artifacts/releases/shohin-p4-seal-2026-12-15/G803TPU0/chip_top.gds.gz` |
| SHA-256 of the compressed file | `e05c6dc21cd6860b5564e9e2610612f2f71b14baa25a5ada32d984abb54b7b67` |
| SHA-256 after decompression | `af172dc597437f4f7aa7a0735c0a3dc8cde97f9f3e02dfd87c8e2bd99744110a` |

The upper-left mark reads **SHO / HIN** on five metal layers. The [generator](../../hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__logo/script/shohin.py) reproduces the seal. Run `make -C hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__logo` in the physical shell to regenerate and check it.

The submission contains the filled layout **before ID insertion**. Keep the stamped precheck output for inspection only. Run `make check-design` in the public checkout to verify the source fingerprints. With the private manufacturing bundle, `make check-release` also verifies both digests and the evidence archives using the [release checker](../../verification/physical/release.py).

## Evidence and exceptions

The seal-specific reports are in `seal-checks.tar.gz`. The original P4 checks in `checks.tar.gz` cover the unchanged circuit. Replaying synthesis and routing reproduced all five routed files byte for byte. A layout comparison found no changes outside the five metal patterns in the logo cell.

- Synthesis and routed equivalence cover 6,296 registers and 16 SRAMs. All 32 data inputs drive one functional load each. The gate checks include arrays of 2, 4 and 8 chips.
- Nine 25 MHz timing corners cleared +1.312 ns setup and +80.5 ps hold. Grounding 404,888 fill rectangles in the sensitivity model gave +1.305 ns and +80.53 ps. At 12.5 MHz it gave +27.081 ns and +80.53 ps. Hold remains the tighter constraint. An additional ±6% derate and 50 ps uncertainty produced a raw −4.47 ps hold result. The separate stability proofs and negative controls for those paths are in `checks/sensitivity` inside `checks.tar.gz`.
- All eleven [return pads](../../verification/electrical/pads/README.md) passed the cell library’s transition limits. The worst loaded rise on `c2h_data[7]` was 4.979 ns, leaving **21 ps of margin** against the 5 ns external limit. Verify edge rates on the assembled carrier.
- The NOR3BB pin-direction audit is in `checks/nor`.
- All 19 backend stages completed. Stream comparison, antenna, density, KLayout DRC and LVS passed. Independent [extraction](../../verification/physical/README.md) checked four supply networks and 418,356 terminals. Its 12 raw source/drain property differences cleared after the documented normalization.
- Stock precheck 1.8.3 completed 17 stages. The strict zero-finding guard flags 28,419 MSLOTMT.1 markers confined to the 72 unchanged bond pads. The [reviewed check](../../hardware/targets/gf180-asic/profile2-fp32/precheck_guard.py) accepts only the recorded source, ID and exact Magic report. Any other result needs review.

See [engineering limits](../../docs/project-status.md) for rail targets, workload restrictions and the difference between simulation and bench validation.
