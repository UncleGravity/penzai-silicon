# Shohin V2 · 32 lanes · December 14, 2026

**Local submission candidate for G803TPU0.** This is the clock-gated, two-row accelerator with four-site capacitor fillers, 16 KiB SRAM and the Angel Viera 2027 artwork. Its manufacturing checks completed with the same accepted bond-pad findings as [the previous layout](../profile2-rev3-lean-2026-12-11/README.md). It has not been uploaded. This is a separate snapshot. The previous handoff and default build remain available.

## Use the correct layout

| Field | Value |
| --- | --- |
| Local file relative to the checkout | `artifacts/releases/shohin-v2-gated-2026-12-14/submission/G803TPU0/chip_top.gds.gz` |
| Top, slot and assembly | `chip_top`, `1x0p5`, wafer.space Run 2 CoB |
| SHA-256 of the uncompressed input | `67cde4bda5767aaf5f0024c75ee87eafa9375c4da9932cefc51faa3179d2bc39` |
| SHA-256 of the local gzip | `52d71f619607c2ab9d5602728ab60df1b2425d5bc0899a6265ae4698d3e1e756` |

This file contains the sealed and filled layout before ID insertion. [Precheck](https://github.com/wafer-space/gf180mcu-precheck/blob/1.8.3/README.md) stamps the project ID. The stamped reference in the evidence is for review only. The [manifest](manifest.json) binds both layouts to the input RTL, synthesis, final route and evidence.

## Why keep this route

- The banked RTL reproduced the mapped netlist byte for byte. Equivalence covered 6,296 registers and 16 SRAMs. All 91 unit tests and 99 powered digital startup and recovery cases passed. A [V2 proof](../../verification/benchmarks/systolic/delivery/banked/proof/README.md) covers legal prefetch during scaling. The two older proofs that assume a different schedule do not apply to this implementation.
- All nine 25 MHz timing corners passed. The minimum setup and hold margins were **+1.313 ns and +80.5 ps**. A separate grounded-fill approximation for all 407,862 dummy shapes gave +1.305 ns and +80.5 ps. At 12.5 MHz the latter results were +27.080 ns and +80.5 ps. Slowing the clock does not improve hold.
- Combining an extra 50 ps of uncertainty with ±6% delay derates produced four apparent hold failures down to −4.8 ps in the fill approximation. SAT on the mapped cones proved each selected data input stable across capture. The feedback and select paths passed with at least 127 ps and 1.55 ns respectively. No constraint was relaxed. The proof covers digital behavior.
- All 32 data inputs, reset and clock each drive one load. The library LEF mislabels C on `nor3bb_2`. Both uses are correctly timed as inputs. Transistor truth tables and a corrected-LEF extraction control showed no change to worst chip slack. Retain this check if tools change.
- All 19 backend stages completed. Stream comparison, KLayout density, antenna and DRC, connectivity and schematic comparison passed. Independent GDS extraction matched after the documented pad source/drain normalization. The raw comparison had 12 property differences and zero unmatched nets, pins or devices. Metal and via tracing verified four power networks and 418,410 connected power terminals.
- Official precheck 1.8.3 completed all 17 stages with the stock PDK. The stock Magic report matches the previous accepted SHA-256 before and after stamping. Its 28,419 MSLOTMT.1 markers merge into 72 stock bond-pad regions, all within the [pad exclusion](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_6_3.html). The local zero-finding wrapper still returns 2. The diagnostic [upstream rule correction](https://github.com/fossi-foundation/open-pdks/pull/600) produced zero findings on both layouts. The official checks used the stock deck.

## Requirements for the new motherboard

The current motherboard ties both positive supplies together. Treat the existing board as a simulation fixture. Use a new CoB-only design for bringing up V2.

1. **Route the actual die domains separately.** Socket pins 9, 46 and 62 feed VDD. Pins 11, 19, 24, 44 and 54 feed DVDD. Pins 10, 18, 25, 45, 53 and 61 share ground. All 56 signals and the 72 die openings matched the [reference board](https://github.com/wafer-space/chip-on-board-wire-bonded-pcbs/tree/8572b309f1fed3c847581968b0dd383083680082/run-2/1x0p5-cob). Generic supply names differ from this bond map. Check the assembled CoB and the actual values of its eight capacitors.
2. **Track both rails closely.** Start board modeling at 3.411 V core and 3.430 V I/O with independent ±0.25% total source errors. Across 162 full-speed cases at that tolerance the local core spanned 3.057–3.561 V, with a 3.570 V maximum at the feeds. I/O reached 3.621 V in the reduced sweep and **3.623 V** in a detailed write. The latter leaves just 7 mV below the 3.63 V model screen. The 138 cases at ±0.5% left about 1 mV at worst. The high-supply write converged at 8 ps and 6.25 ps after three coarser attempts hit a solver limit. The two I/O peaks agreed within 0.040 mV. Independent grid integration agreed on the core extrema within 0.19 mV. The 48 slower cases at ±0.25% stayed above 3.088 V. Regulator selection needs a new board model and a complete error budget.
3. **Sequence, isolate and reset.** Avoid a sustained interval with either supply alone. Keep I/O slightly ahead on the way up and behind on the way down. A simulated 20 µs I/O-only dwell drew 33–40 mA from digital pads alone. The extracted input stage has cross-domain junctions. In the stressed write the peak modeled VDD−DVDD fell from 597 to 431 mV under closer tracking. No guaranteed positive differential or latch-up immunity was established. Isolate the host until both rails and its clock are valid. Hold reset for four clocks and allow four clocks after release. For warm reset, finish the last pulse and stop low before asserting. Unrestricted reset timing fails. Start at 12.5 MHz with a single row and separate transfers.
4. **Recheck the complete link.** The timing fixture uses provisional loads and zero board flight time. In a matched readback model, 68 Ω on the eight returns reduced undershoot from −0.392 to −0.144 V and added at most 0.152 ns at 48 tested threshold crossings. Start there and re-extract the new board. Validate clock, data, reset and chip selection at the receiver. Repeat the supply tests with actual regulator impedance, ramp, tolerances, capacitors and simultaneous loads.

The [banked implementation guide](../../verification/benchmarks/systolic/delivery/banked/reproduce.md) covers the RTL and physical flow. The local evidence archive contains the test scripts, raw check summaries and restore instructions. All results apply only to the recorded hashes.
