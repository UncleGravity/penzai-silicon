# Shohin on GF180MCU

Use **P4** with the [P4 carrier](../../hardware/boards/shohin/README.md) and [four-group KR260 bridge](../../hardware/targets/kr260-host/README.md). The power pinout differs from the three-pair module even though the connector fits. Check the file digest against the [manufacturing record](manifest.json) before changing the portal entry. Both layouts use the same ID.

## Manufacturing input

| Field | Value |
| --- | --- |
| Manufacturing ID | `G803TPU0` |
| Top, slot, packaging | `chip_top`, `1x0p5`, CoB |
| Local upload file | `artifacts/releases/shohin-p4-2026-12-15/G803TPU0/chip_top.gds.gz` |
| SHA-256 of the file to upload | `4ff873433f1fbec199f473294105f6a5596e319e518a9d54d2be8940995d8f2d` |
| SHA-256 after decompression | `a7fdf5aa872c210cc45abb280b71178ea2f57098b4015e89d4cae35c435fb039` |

The upload is the filled layout **before ID insertion**. Keep the stamped precheck output for inspection only. The [release checker](../../verification/physical/release.py) checks both digests and the local evidence archives with `make check-release`. The public checkout contains source fingerprints. Manufacturing files and private simulations live outside Git.

## Evidence and exceptions

- Synthesis and routed equivalence cover 6,296 registers and 16 SRAMs. All 32 data inputs drive one functional load each. The gate checks include arrays of 2, 4 and 8 chips.
- Nine 25 MHz timing corners cleared +1.312 ns setup and +80.5 ps hold. Grounding 404,888 fill rectangles in the sensitivity model gave +1.305 ns and +80.53 ps. At 12.5 MHz it gave +27.081 ns and +80.53 ps. Hold remains the tighter constraint. An additional ±6% derate and 50 ps uncertainty produced a raw −4.47 ps hold result. The separate stability proofs and negative controls for those paths are in `checks/sensitivity` inside `checks.tar.gz`.
- The eleven return pads use the 5 ns output transition limit from the actual pad library. The generic 1 ns assumption remains a separate design risk. The NOR3BB pin-direction audit is in `checks/nor`.
- All 19 backend stages completed. Stream comparison, antenna, density, KLayout DRC and LVS passed. Independent [extraction](../../verification/physical/README.md) checked four supply networks and 418,356 terminals. Its 12 raw source/drain property differences cleared after the documented normalization.
- Stock precheck 1.8.3 completed 17 stages. The strict zero-finding guard flags 28,419 MSLOTMT.1 markers confined to the 72 unchanged bond pads. The [reviewed check](../../hardware/targets/gf180-asic/profile2-fp32/precheck_guard.py) accepts only the recorded source, ID and exact Magic report. Any other result needs review.

See [engineering limits](../../docs/project-status.md) for rail targets, workload restrictions and the difference between simulation and bench validation.
