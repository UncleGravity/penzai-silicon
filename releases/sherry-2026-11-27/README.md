# Sherry prototype candidate · 27 November 2026

The selected 32-lane, 16 KiB ASIC uses the reinforced west power grid, four short signal routes and the original operand feeder. The two targeted slew violations are closed. The design meets the modeled 25 MHz synchronous timing constraints. Electrical and antenna violations remain, including on the limiting setup path.

## What changed

| Measured on the same nine process and extraction corners | Reinforced grid + four short routes | Selected layout |
|---|---:|---:|
| Worst internal setup slack | +1.111335 ns | +1.441222 ns |
| Worst internal hold slack | +0.039331 ns | +0.039371 ns |
| Worst transition on either targeted receiver at fast silicon / max RC, limit 1.500 ns | 1.501124 ns | 0.845576 ns |
| Foundry antenna polygons on merged pre-fill GDS | 2,077 | 884 |
| Native antenna nets / pins | 342 / 461 | 109 / 166 |
| Unique nets with any electrical violation | 722 | 711 |
| Nets exceeding slew / capacitance / fanout, across all nine corners | 688 / 160 / 34 | 656 / 150 / 69 |
| Slow silicon / max RC, slew / capacitance / fanout report rows | 4,802 / 152 / 34 | 4,615 / 142 / 69 |

Both targeted receivers sit downstream of the same buffer, `fanout9669`. Increasing its drive from 2× to 4× and adjusting the adjacent pin access brought their worst transitions over **all nine corners** to 1.252958 ns and 1.252944 ns. The limiting corner is slow silicon with maximum extracted RC. The four short functional connections and all four supply networks are retained. Another 21 combinational drivers fit into ordinary filler space. Two additional trial swaps failed Metal1 spacing and were discarded.

## What is causing the remaining findings?

**Antenna.** These manufacturing checks measure the metal connected to a transistor gate while the chip is being etched. One net can produce many marker polygons. Cutting 22 remote diode branches removed 30.14 mm of metal and 31 remote diodes. We added 116 protection diodes at local sites and kept 117 short layer changes that improved the foundry result. These changes cleared 233 whole nets. Every remaining failing net/layer pair already failed on the control.

| Cause on the final mask | Net/layer/component observations | Foundry polygons |
|---|---:|---:|
| Functional wire exceeds what the connected diffusion can protect | 70 | 664 |
| Functional wire has no connected protection at the failing manufacturing stage | 29 | 113 |
| More than half the wire lies outside the functional path | 9 | 93 |
| A diode exists on the net but is disconnected at the failing manufacturing stage | 4 | 14 |

Metal5 accounts for **702 of 884 polygons** on 70 nets. Their median functional tree is 1.28 mm. The local search found no accessible free site on 50 of those nets and too few sites on another 13. A Metal2 case involves the clock tree.

**Electrical.** The following groups are exclusive and sum to 711 physical nets. Individual nets may exceed more than one electrical rule.

| Primary physical cause | Nets |
|---|---:|
| More than 90% of extracted wire capacitance lies on functional paths | 613 |
| Mixed functional routing and branches serving only diodes | 23 |
| At least half of extracted wire capacitance lies on diode branches | 9 |
| Internal driver exceeds only the fanout count after diode insertion | 21 |
| Pad drives two on-die inputs against a limit of one | 34 |
| External load on an output pad/package terminal | 11 |

The protection diodes took **35** internal drivers from nine counted loads to ten. Fourteen of these drivers also have a functional-route electrical violation and are already counted in the first three rows. Across all corners, 755 pin/corner/rule findings cleared and 456 appeared. Of the new findings, 315 are the fanout count on those 35 nets, 130 are slew on new diode pins and 11 are slew on existing functional pins. Those 11 entries involve four nets and exceed 1.500 ns by at most 0.004011 ns. The final placement offers no pin-compatible, ordinary-filler-only drive upgrade on any of the four. Swapping to a larger buffer also leaves the design-wide fanout limit of nine in force.

The global router's estimate omitted explicit coupling between neighboring wires. On the starting layout, 634 predominantly functional nets failed electrical checks. Their median extracted capacitance was 4.68× the routing estimate, with similar wire lengths in both views. Length- and layer-matched passing controls measured 3.54×. The greatest selected-edge transition on the final critical setup path is 2.706 ns against a 1.500 ns limit. This matters when interpreting positive timing slack. Next, use extracted coupling to identify where to split long functional runs, and reserve nearby protection and repeater sites before routing. The data, clock and reset pad-entry forks are a separate design problem. An 18-data-pin pilot cleared all 18 targeted fanout rows under native DRC; the full 32-pin retrofit caused 16 shorts.

A separate layout replaced two redundant older diodes with fillers and trimmed their stubs. It passed both routing checks, retained exactly the same foundry antenna markers, and reproduced all nine timing margins. It reduces fanout flags from 69 to 67 and affected electrical nets from 711 to 710. The powered-gate, rail and host-link qualification below applies to the selected layout with 69 fanout flags. Both layouts are identified in the evidence inventory.

## KR260 link at 25 MHz

The modeled FPGA-to-chip setup/hold margins are +8.075 / +6.780 ns. Chip-to-FPGA margins are +4.884 / +6.826 ns at the selected +7.5 ns return sample. The forwarded clock uses a 23 ns high phase and a 17 ns low phase. Its worst pulse margin is +0.555 ns beyond the 1 ns reserve. The early SRAM-return hold check retains +15.976 ns.

The model composed 408 forward and 120 return edges. We refreshed 54 of 105 forward signal/corner cases and 58 of 60 return cases. The model reused the waveforms of the remaining cases after matching their inputs. Across 84 protocol-compliant and sensitivity patterns on two selected victims of the 300 mm ribbon, the compliant setup/hold margins were +3.998 / +8.890 ns. Receiver recovery with slow inputs and far-end asynchronous IRQ still need hardware validation. Independent replay of 16 downstream IRQ clamp cases reproduced a worst 30.27 mA at the populated R80 value of 0 Ω and 8.62 mA with the 33 Ω alternative, against the modeled 10 mA limit.

## Power on the selected grid

We ran the first 1 × 64 × 128 tile after reset with identical signed 3:4 weights through both readers. The independent powered-gate captures produced identical 1,024-byte accumulator results. At fast silicon and 3.6 V, modeled full-chip supply current for these windows was 93.518 mA raw and 92.244 mA packed. With the four-short-route control the corresponding values were 93.548 mA and 92.273 mA. The power analysis now uses the same carrier-load table as STA for all eleven outputs.

At 80 °C, the model used a 3.323985 V regulator, the modeled switch and board losses, and maximum extracted grid resistance. The GF180 cell/SRAM characterization floor is 3.000 V.

| Workload | Package round-trip resistance | Lowest cell supply | Lowest SRAM supply |
|---|---:|---:|---:|
| Raw | 0.52 Ω | 3.029644 V | 3.048492 V |
| Raw | 0.66 Ω | 3.020525 V | 3.039285 V |
| Packed | 0.52 Ω | 3.035335 V | 3.054288 V |
| Packed | 0.66 Ω | 3.026442 V | 3.045309 V |

At 85 °C and 3.423391 V source, modeled hot core currents were 77.182 mA raw and 75.230 mA packed. The finest metal mesh (62.5 nm) put 1.881 mA through the 0.91 µm-wide Metal1 ground-pad connection. This is **2.06665 mA/µm, or 98.88% of its 2.09 mA/µm limit**, versus 98.91% on the four-short-route control. The preceding 125 nm solve gave 98.87%. No modeled wire or via crossed its limit. These are window-average currents on two first-tile workloads; peak switching, package variation and other workloads still matter.

## Independent physical checks

OpenROAD found zero detailed-routing violations. The GF180 pre-fill base-mask deck found zero markers. The separate antenna deck found the 884 polygons above. Magic and Netgen uniquely matched the extracted pre-fill GDS to the powered gate netlist, including all 16 SRAM macros (56,880 transistors each) and both junctions of all 2,367 protection diodes. The only excluded instances were the five pinless artwork/ID masters. There were zero final LVS device, net, pin or property mismatches. The powered gate netlist passed both one-package and two-package functional tests. The array regression exercised one, two, four and eight RTL packages with powered pad/SRAM models, and the KR260 matrix player passed its smoke test. The production repair flow reproduced the ODB, DEF and powered netlist byte for byte. A second extraction reproduced the three SPEFs apart from their timestamps.

## Reproduce the checks

Use the pinned Nix environment and GF180 PDK. The normal finish target verifies the layouts to which the repairs apply. Cold-route source snapshots, the final DEF and powered netlist, and the three SPEFs are checked before timing. The [evidence inventory](inputs.json) records the hashes for the separately stored layout, electrical results, power and board replay inputs.

```sh
make test
make build-first-silicon sim-gl
make foundry-antenna
make verify-release replay-irq replay-power
```

The previous [25 November candidate](../sherry-2026-11-25/README.md) can still be verified with `RELEASE=sherry-2026-11-25`. The model and PCB sources are shared between the two revisions.
