# Shohin on GF180MCU

This is the manufacturing record for Shohin, submitted to wafer.space for
fabrication on the GlobalFoundries 180 nm process.

Check the [carrier pinout](../../hardware/boards/shohin/README.md#where-the-power-goes)
before fitting a module. Shohin needs separate supplies for five core and
three I/O contacts. Modules with different wiring can fit the same socket.
See the [KR260 bridge](../../hardware/targets/kr260-host/README.md) for the FPGA interface.

## Manufacturing input

| Field | Value |
| --- | --- |
| Release date | 2026-12-15 |
| Manufacturing ID | `G803TPU0` |
| Top cell | `chip_top` |
| Slot and package | Half slot (`1x0p5`), chip on board (CoB) |
| Submitted file in the private archive | `artifacts/releases/shohin-p4-seal-2026-12-15/G803TPU0/chip_top.gds.gz` |
| SHA-256 of the compressed file | `e05c6dc21cd6860b5564e9e2610612f2f71b14baa25a5ada32d984abb54b7b67` |
| SHA-256 after decompression | `af172dc597437f4f7aa7a0735c0a3dc8cde97f9f3e02dfd87c8e2bd99744110a` |

Identify the layout by its hash. The same manufacturing ID can cover
multiple files. Both hashes refer to the layout **before ID insertion**.
The stamped precheck output is for inspection only.

Run `make check-design` from the repository root to check the public inputs
against the [manifest](manifest.json) and [carrier review](../../hardware/boards/shohin/review.json).
With the private bundle, `make check-release` also checks the archives and both
hashes. The [ASIC guide](../../hardware/targets/gf180-asic/README.md) covers layout reproduction.

## Evidence and exceptions

The private bundle contains circuit reports in `checks.tar.gz` and artwork
checks in `seal-checks.tar.gz`. Repeating synthesis and routing reproduced
all five routed files byte for byte.

### Timing and I/O

| Timing analysis | Minimum setup margin | Minimum hold margin |
| --- | ---: | ---: |
| Routed chip, 25 MHz across nine corners | +1.312 ns | +80.5 ps |
| Grounded metal fill, 25 MHz | +1.305 ns | +80.53 ps |
| Grounded metal fill, 12.5 MHz | +27.081 ns | +80.53 ps |

The fill test connects all 404,888 metal fill rectangles to ground in the model.
An additional stress test with ±6% delay variation and 50 ps uncertainty
produced **−4.47 ps** raw hold slack. See `checks/sensitivity` in
`checks.tar.gz` for the affected paths, stability proofs and negative controls.

All eleven [return pads](../../verification/electrical/pads/README.md) passed
the cell library’s transition limits. The slowest modeled rise was 4.979 ns
on `c2h_data[7]`, leaving **21 ps** against the 5 ns external limit.
Measure the edges on the assembled carrier.

### Circuit and layout checks

- Equivalence checks after synthesis and routing cover 6,296 registers and
  16 SRAMs. Each of the 32 data inputs drives one functional load. Gate
  simulations also cover arrays of 2, 4 and 8 chips. See `checks/nor` for
  the NOR3BB pin-direction audit.
- All 19 backend stages completed. Layout comparison, antenna, density,
  KLayout design rules and layout versus schematic checks passed.
  [Independent extraction](../../verification/physical/README.md) checked
  four supply networks and 418,356 terminals. Normalizing source and drain
  orientation resolved all 12 device property mismatches.
- The wafer.space precheck (1.8.3) completed all 17 stages. The project's
  strict check flags 28,419 `MSLOTMT.1` markers, all confined to 72 bond pads.
  The [exception](../../hardware/targets/gf180-asic/profile2-fp32/precheck_guard.py)
  applies only to the recorded layout, manufacturing ID and exact Magic
  report. Any other result needs review.

The **SHO / HIN** seal in the upper left changes only five metal patterns
in the logo cell. To [regenerate](../../hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__logo/script/shohin.py)
and check it, run `make -C hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__logo`
in the [physical shell](../../nix/README.md).

See [engineering limits](../../docs/project-status.md) for supply targets,
workload restrictions and measurements to make on the bench.
