# Fanout layout review · 6 December 2026

> Historical comparison through December 6. The measurements and commands below refer to earlier RTL, saved local builds and board revisions. Start with [project status](../../docs/project-status.md) for the active design.

**Rev 3 design under test** — 16-lane multiplier-free Radix-4 Modified Booth low-bit FP32 matrix accelerator on GF180MCU 180 nm (3.3 V, `1x0p5` CoB slot, `50 µm` M3/M4 PDN mesh), adding `K ≤ 256` tiles, zero-activation Booth skip, and a fused streaming `ReLU`/`SiLU` + Bank-3 → Bank-2 K32 INT8 requantizer (`fp32_epilogue`).

**Fanout candidate at the time of review** — the [fanout repair](#fanout-repair) of the warm-reset route preserves the RTL and clock phase. It passes 25 MHz with +7.124 ns setup and +49.5 ps hold. The original [warm-reset layout](#clock-gated-candidate) is the comparison. Older measurements below retain their original scope. Use the [build guide](../../hardware/targets/gf180-asic/README.md) to choose the exact layout.

**Release remains on hold.** The 11 output pads exceed the library transition limit. The [I/O investigation](#io-investigation) also found a slow return-byte release during warm reset and local supply bounce. The [polling motherboard](#polling-motherboard-and-kr260) clears the earlier ribbon clamp screen in simulation. This board used 41.2 Ω at R67. The slow 70% recross and the small voltage reserve still need bench checks. See [prototype checks](#prototype-checks). Final submission also requires the assigned shuttle ID.

**Startup review.** The routed logic passed [equivalence and recovery checks](#startup-and-equivalence). The [updated KR260 and Penzai bridge](#guarded-kr260-bridge) waits for the low phase and asserts warm reset one FPGA cycle later. Emergency isolation stays immediate. See the [system checks](#system-and-release-checks) for the routed host and motherboard limitations.

---

## Prototype checks

The [bring-up procedure](../../hardware/boards/bringup.md) covers the guarded Penzai
bridge, the 41.2 Ω motherboard and a three-feed dummy. Older reports below
retain their original routes, software and resistor values.

* **Startup.** Once enabled, detected loss of power or clock cancels the request
  during startup and warm reset. The eight-cycle guard waits for qualified
  enable. Simulated early enable to first rise was 111 ns. Require INFO and
  a known answer after every restart. The power-good threshold alone cannot
  enforce a 3.0 V local floor.
* **Reset.** At 41.2 Ω ±1%, 100 ppm/°C the sampled split-supply and drift
  cases stayed inside the ±0.300 V excursion screen. In the 3.28 V diagnostic
  the peak above the rail was 281 mV. All 56 edges crossed the fixed logic
  thresholds once. The lowest rebound at the 3 V weak corner was 2.006 V.
  Relative to a 70% threshold it still recrossed.
* **Power.** The corrected stack parser includes locked thicknesses and extra
  plies. With three core feeds, hot copper bonds and 10% extra core switching
  current, the minimum of three recorded windows was 3.017 V (Q8). A separate
  0.300 Ω per wire case with 20 mV extra sustained source loss reached 2.997 V.
  The added loss is hypothetical. Check the actual supply and contact sharing.
* **Density fill.** Treating the 436,982 final metal-fill rectangles as grounded
  in a temporary DEF gave +7.098 ns setup and +49.08 ps hold across nine corners.
  This [sensitivity run](../../hardware/targets/gf180-asic/profile2-fp32/fill_timing.py)
  does not characterize floating fill. The production DEF and GDS are unchanged.
* **Final Penzai route.** The single power-good permit implementation
  (`ebf2544cd317…` checkpoint, `12b3fa0b36fa…` bridge top) passed Vivado
  with +1.723 ns setup and +0.010 ns hold. Minimum permit recovery/removal
  were +9.203/+0.214 ns. No bypass was found from either PG synchronizer
  to enable. The earlier two-term PG gate is superseded. The physical
  switch has no feedback to the host, so check software disarm before ARM.
* **25 MHz link.** With the new host, nine ASIC corners and two FPGA corners,
  all 1,584 paths per mode passed before coupled ribbon adjustments. Return
  setup/hold were +6.344/+6.234 ns steady and +0.533/+6.234 ns including
  release. In the 36 controlled reset cases, holding STA slew fixed and
  charging all sampled receiver delay shifts leaves +6.835 ns last hold,
  +66.368 ns restart setup and +11.517/+8.003 ns release setup/hold.
* **Polling ribbon.** Keep 300 mm and the 33 Ω / 33 pF branches. The matched
  coupled correction leaves +1.725 ns forward setup and +6.492 ns hold.
  The wider 300 mm sweep leaves about +1.26 ns of setup. Eight of 242 cases
  recrossed 0.8 V at D17 or D19 package pins, with none at 1.5 or 2.0 V.
  Probe the actual bus. The 27 pF trial introduced internal rebounds and
  higher clamp current.
* **Output switching.** All 66 isolated cases passed at both time steps.
  Aligned eight-bit toggles also preserved logic in a shared-bond model.
  The largest extra delay in three matched profiles was 0.134 ns. A fast
  diagnostic at 3.3735 V with five assumed parallel pairs gave a local
  I/O differential peak of 3.694–3.757 V depending on input capacitance.
  Verify package, I/O ring impedance and transient limits. This is separate
  from the core-voltage replay and from the socket ceiling. The library
  transition check still fails. See local `build/verification/closure-dec5/`
  for the routed image, reports and final input verification.
* **Assembly.** The [production notes](../../hardware/boards/manufacturing.md)
  cover the HRO receptacle, the corrected via-fill coordinate and the 3.3 V
  socket. The draft export matches 172 motherboard and 126 module placements.
  Check both USB plug orientations on each board. Require at least 0.05 mm
  to the edge after uncertainty. Verify the narrow lands with the fabricator.
* **SiLU.** The routed circuit reaches 0.004038 absolute error against a
  0.004 target. An isolated segment-18 base change from 2025 to 2026 gave
  0.00377346 with 8,200 matching RTL, Python and Penzai C++ vectors. This
  trial is absent from the timing and power candidate. Decide the numerical
  requirement before freezing the release.

### I/O investigation

The December 7 review used the fanout candidate GDS `641edfec944f…` and the
41.2 Ω motherboard. The local evidence is in `build/verification/io-dec7/review.md`.
These results refine the earlier output-switching estimates.

* **Warm reset first.** A powered INFO response left 0x99 on the byte.
  During an enabled restart, the ASIC released the byte before it reached
  zero. With the fitted 10 kΩ pull, bit 7 spent 167–188 ns between 2.0 and
  0.8 V at U1. A one-clock preclear reduced this to 0.41–0.79 ns. Test
  driving zero through warm reset, including interrupted transfers. Preserve
  isolation and review the high-impedance contract for multi-chip boards.
* **Libraries.** The shuttle PDK remains `90e033ba`. Upstream logic
  `d954799a` and SRAM `d41c7447` match. The I/O change from `4e55e60c`
  to `d12575a8` affects five Xschem symbols only. The slow-corner
  fast-mode rise still starts at 1.169 ns with no external load against
  the 1 ns rule. On routed bit 7 the extracted pad rise reached 3.160 ns.
* **Package.** With 40 ns between aligned byte changes, the local I/O rail
  peaked at 3.719 V for a 3.3735 V source and 3.797 V for a 3.442 V source.
  Receiver logic passed all 26 completed package cases. The largest thin
  gate differential was 3.557 V. The [GF180 reliability guidance](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_1.html)
  treats oxide stress and supply limits separately. The simulations use
  actual pad and CoB geometry with assumed wire loops, contacts and bypass.
  The earlier spatial core-voltage replay and 25 MHz STA remain separate.
* **Quiet D31.** Solving the routed D31 input together with the switching
  byte and 28 coupled wires gave about 0.45–0.46 V below local I/O ground
  for the peak excursion. The time beyond the conservative 0.30 V screen
  was about 0.6 ns. No false high appeared. Confirm the actual bond geometry
  and injection limits before accepting this case. The pin current includes
  capacitive current and cannot be interpreted as substrate injection.

## Saved ungated Rev 3 comparison

The December 4 recheck used [template 1.6.2 and the pinned toolchain](../../nix/README.md), PDK `90e033ba` and fresh extraction on the saved Rev 3 layout. The original routing, powered netlist and GDS are unchanged. The new reports are under `build/asic/rev3-qualification/hotpatch/recheck/eco-final/`. Earlier results for the other targets retain their original provenance.

| Gate | Result | Artifact |
|---|---|---|
| **RTL, Python & C++ Bit-Exactness** | 49,224 wire bytes + live `STATS` exact across all 5 formats (`Q1_0`, `Q2_0`, `SHERRY34`, `Q4_0`, `Q8_0`), `K ≤ 256`, `ReLU`/`SiLU` (`< 0.004` abs err), `REQUANT_TO_BANK2`, `x == 0` Booth skip, 4 KiB bursts, ping-pong overlap; 46/46 Python unit tests. Prior Penzai C++20 `CpuRef`/Verilator/GGML plugin tests PASS | `verification/sim/test_fp32_endpoint.py`, `penzai/tests/` |
| **Formal Proofs** | 7/7 SymbiYosys tasks PASS (`ingress_equivalence` sync/async PDR + Cover; `fp32_bank_overlap` BMC + unbounded PDR + Cover proving `$countones(mem_valid) ≤ 1` under overlap) | `build/asic/rev3-qualification/hotpatch/formal/` |
| **Powered Gate Sims (1 & 2 Chip)** | 100% PASS (4-state zero-X) on `chip_top.pnl.v` with real OCD pads + 16×/32× real GF180 SRAMs (all 5 formats, 1 KiB burst, concurrent ping-pong `WRITE`, `STATS`, `WAIT`, async reset tri-state) | `build/asic/rev3-qualification/hotpatch/recheck/eco-final/{chip,array}/` |
| **Internal timing and electrical limits** | All nine corners meet 25 MHz with at least +7.034 ns setup and +0.0729 ns hold. No internal slew, capacitance or library fanout violations. The project limit of nine loads flags 286 clock drivers (up to 20 loads) and four other drivers (10 loads each). | `build/asic/rev3-qualification/hotpatch/recheck/eco-final/signoff/signoff-report.json` |
| **ASIC pin fixture** | All 32 data inputs drive one load each. Maximum core-side forward and return slews are 0.871 ns and 0.204 ns. The SDC uses zero external flight time and 5 pF loads. | `eco-final/host-link-review/host-link-report.json` |
| **Core supply** | **Open.** At 10 ps with 16 × 12 zones, the minimum is 3.00033 V at burst-average switching and 2.99557 V at high activity. The 5 ps high-activity replay reaches 2.99537 V. | `eco-final/transient-ir/transient-ir-report.json` |
| **Physical Backend & Netgen LVS** | `40.29%` stdcell util (`50,688` stdcells, `4,814` FFs, `545` CTS bufs, `86,911` fillers) · **0 DRT DRC**, **0 KLayout DRC**, **0 Magic DRC**, **0 Antenna**, **0 Density**, **0 XOR**, **0 IllegalOverlap**, Netgen LVS **Circuits match uniquely** (`36,289` devices / `35,191` nets) | `build/asic/profile2-rev3/backend-final/final/` |
| **Shuttle** | 1.8.2 with PDK `90e033ba` passed 17/17 stages on release GDS `88d1ba8b…`. All 176 KLayout decks completed. Magic loaded the actual top. With placeholder ID `00000001`, the exported geometry matches both the stamped database and the previous 1.8.1 export. | `build/asic/rev3-qualification/precheck182/verified.json` |
| **PCB & Bring-up Tooling** | Motherboard & ECP5 KiCad ERC/DRC 0 violations (`make pcb-check`), `make host-prepare` + `make pcb-sim` PASS (52 module / 150 motherboard nets), ECP5 Profile-2 Rev 3 Yosys synthesis PASS (`8 DP16KD`, `17 MULT18X18D`, `8,524 LUT4`) | `hardware/boards/`, `hardware/targets/{kr260-host,ecp5-accelerator}/` |

### Additional GDS extraction check

The updated stock DEF-based Magic and Netgen check matched 36,289 devices and 35,191 nets. The **stock direct GDS extraction** still fails on this I/O library. Magic 8.3.706 with the stock `90e033ba` deck reported 22 well-overlap markers inside four I/O subcells. All 22 reproduced on the PDK library alone. The flat `bi_24t` extraction also missed all 20 DSS transistor fingers and failed its standalone circuit comparison. This affects the pad simulation workflow even though the official shuttle DRC passed.

In a disposable copy, reversing the order of two pairs of 6 V DSS recognition rules restored those devices. All three extracted signal pad types then matched their schematics. The resulting `bi_24t` capacitance netlist matched the previous extraction byte for byte. Replacing just those three pad definitions in the GDS comparison, with five verified zero-pin artwork cells excluded, produced a unique Netgen match on all 35,191 nets. That diagnostic does not clear the stock extraction errors. The official tools and GDS remain unchanged. See `build/asic/rev3-qualification/hotpatch/lvs/` for `order6.diff`, `order-all.log` and the original reports.

The repeatable [pad extractor](../../hardware/targets/gf180-asic/profile2-fp32/pad_pex.py) now verifies the source and effective Magic deck hashes, uses a local copy with the two DSS rule pairs reordered, and checks all 8 nFET and 12 pFET output fingers before ngspice. No installed technology files are changed. Running with `--stock-magic` reproduces the failure. The three signal pad types each matched their reference circuits uniquely after flattening, with zero illegal overlap markers. Their physical layer XORs were empty. All 17 transistor checks reproduced the previous results, including two nonconvergent unloaded rising-edge runs. See `build/asic/profile2-gated/qualification/magic/`.

The whole-chip diagnostic on the **saved GDS** also passed. A scratch copy flattened only the three pad masters, with identical polygons and an exact comparison outside them. The local extraction deck cleared all 22 overlaps. The extracted circuit initially had 12 mirrored transistor property mismatches. Normalizing source and drain orientation in those three masters preserved the top-level SPICE text and gave a unique match (36,038 reduced devices, 35,191 nets, zero LVS errors). Netgen treated fill5 and fill10 as black boxes. Five pinless artwork instances were checked separately. The logs retain 16 repeated supply-label and three SRAM capacitor warnings. This diagnostic leaves the stock extraction failure visible. See `build/asic/profile2-gated/qualification/magic/whole-checked/scope.json` and `magic/whole-oriented/metrics.json` under the same qualification directory.

## Saved ungated power screen

The powered Q8 test checks an 8 × 16 tile at K=256 while writing and reading back the next 4 KiB panel. The measured overlap covers the write. The simulation matched the result and panel bytes. Both edges reach all 4,814 registers on every one of the 1,878 cycles. The Liberty library reports zero internal register power. Unloaded TT transistor simulations of the two actual register types supply the missing current. The model mixes constant and alternating inputs by measured Q toggle rate, shifts the waveforms by routed clock arrivals and leaves clock and output net charging in OpenSTA.

| Clock and logic power | OpenSTA | Added register estimate | Combined |
|---|---:|---:|---:|
| Burst average | 72.59 mW | 32.72 mW | 105.31 mW |
| Busiest five cycles by nonclock toggles | 90.26 mW | 34.70 mW | 124.96 mW |

These numbers exclude SRAM and pads. The rail model adds SRAM read, write and idle waveforms separately and counts 2.260 nF of capacitance once. It uses the extracted 50 µm grid, three supply pairs, a 3.2945 V source, 1.28× metal resistance, 16 × 12 logic zones and 16 SRAM ports. Each window repeats for five cycles with 32 combinations of SRAM operation, active bank, current profile and skew. Each of 624 active clock buffers and balance loads contributes a 0.6 ns pulse at its nominal routed output arrival on each edge, sharing the cell energy equally. Register currents separately include leaf arrival differences. The rail solver distributes clock and logic loads separately using their own grid sinks. Register internal current is shared equally by all 4,814 exact VDD/VSS terminal pairs. Of those, 1,993 lacked current sources because Q stayed constant. The solver reconstructs these from the placed cell orientation and the known terminal offsets on that rail, then requires an exact mesh node match. Local capacitance is shared across the terminals within each zone.

| Saved layout, 16 × 12 zones | Burst minimum | High-activity minimum | High-activity cases below 3 V |
|---|---:|---:|---:|
| 10 ps | 3.00033 V | 2.99557 V | 4/32 |
| 5 ps | 3.00012 V | 2.99537 V | 4/32 |

The limiting point is on M1 at (1154.75, 651.47) µm about 0.67 ns after the falling edge, with bank 0 writing. The test combines the busiest measured logic window (cycles 1252–1256, zero-based) with each bank and skew. The actual five-cycle trace writes bank 1. Even that bank's worst sensitivity falls to 2.99630 V at 5 ps. A 100 mA DC load gives maxima of 36.47 mA per VDD connection and 34.64 mA per VSS connection against 119.13 mA at 85 °C.

The earlier 2.99981 V estimate used the previous toolchain. The new replay includes a different clock power estimate on the same geometry. The model omits pad current and glitches and approximates clock pulse shape, register energy, local decoupling and package impedance. The artificial concentrated-switching case reaches 2.767 V at 5 ps. This is a sensitivity test outside the measured switching profile.

## Clock-gated candidate

The original warm-reset control is `build/asic/profile2-warm-reset/candidate` (powered netlist `d87855b3…`). The original gated layout and the ungated GDS are unchanged. The [scaler](../../hardware/ip/accelerator/core/fp32_block_scaler.sv) clocks its seven valid bits on the main link clock so reset can clear them while 1,166 FP payload registers sleep. The [engine](../../hardware/ip/accelerator/core/fp32_matmul_engine.sv) still opens the MAC branch for unpacker reset. The descriptor and scales keep their original clock. The host still holds reset for four rising edges and waits four more after release. No protocol, latency, SRAM, lane count or FPGA clock change.

The local reroute reused two existing clock buffers with unused outputs. Outside fill cells, the only changed connections were those outputs, seven clock inputs and one input of the FP enable OR gate. Both OR inputs now receive the phase decode, so the placed gate acts as a buffer. See `candidate/local.tcl`, `candidate/finish.tcl` and `qualification/connections.json` under the working build. A fresh synthesis of the RTL produced the same register counts in all four clock branches. The routed data came from the local reroute. A new full build will have different instance names and must be checked independently.

| Check | Previous gated route | Warm-reset route |
|---|---:|---:|
| Worst setup, nine corners | +7.130 ns | +7.131 ns |
| Worst hold, nine corners | +48.6 ps | +47.1 ps |
| Clock-gate setup / hold | +11.32 / +1.327 ns | +11.31 / +1.328 ns |
| Minimum pulse slack | +10.605 ns | +10.605 ns |
| Warm reset, first window at 5 ps | 2.99755 V | 3.04761 V |
| Q1 peak, nominal sweep | 3.01009 V | 3.01078 V |
| Q1 peak, +10% core current sweep | 2.99448 V | 2.99523 V |

The 40 ns period, 23 ns high time and SDC are unchanged. All 252 setup and hold checks into and out of the seven registers passed with at least 257.9 ps hold. Native routing and antenna checks reported zero violations. All supply nets are connected. Internal slew, capacitance and library fanout limits pass. The 32 input data pads each drive one load.

The paired [reset test](../../verification/sim/phase_reset_tb.sv) matched 68,043 non-reset edges over 15 states at two reset phases. It varies the first job after each reset, checks its descriptor and verifies the FP clock stays on while the pipeline has data. Both RTL modes matched 49,224 reference bytes and live counters. All 60 unit tests, the powered one- and two-chip gate simulations and the Penzai bridge replay passed. All nine tasks in `make formal` passed, including the bank 2 read and FP clock exclusion below.

### Workload and reset voltage

After Q8 readback the powered netlist runs four reset and four release clocks with SRAM idle. The FP branch has zero pulses in that interval. The first new job selects the other weight bank and returns the expected result. Across all four five-cycle reset windows, the 5 ps minima were **3.04761, 3.05449, 3.05504 and 3.05503 V**. All 64 window cases passed. The first window at 10 ps reached 3.04801 V. At 5 ps the lowest logic rail was at the same point and time as before (2688.03, 1332.05 µm at 74.09 ns). The improvement was **50.06 mV**.

The model uses a 3.294495 V source, 1.28× metal resistance, a 16 × 12 grid and 2.244 nF of placed capacitance. A completely inactive clock branch contributes no pulses. Its register terminals and passive decoupling stay in the mesh. The runs cover both clock edges. They sample a busy average and selected five-cycle windows, with no cold start, full I/O switching, glitch current or measurements from silicon.

All **512 nominal compute cases** passed at 5 ps. Each workload uses a busy average and its busiest five-cycle window by scalar transitions, each with 32 bank, operation and skew combinations. The right column keeps the four combinations matching the commands sampled at the SRAM pins. These are window minima.

| Compute window | Conservative sweep | Observed bank and operation |
|---|---:|---:|
| Q1 | 3.01078 V | 3.04615 V |
| Q2 | 3.01572 V | 3.03903 V |
| Sherry | 3.01401 V | 3.04669 V |
| Q4 | 3.01670 V | 3.03884 V |
| Q8 | 3.01719 V | 3.03910 V |
| Q2 with SiLU and requantization | 3.02416 V | 3.04027 V |
| Q8 zero skip | 3.01460 V | 3.03886 V |
| Q8 alternating host data | 3.01795 V | 3.04716 V |

With 10% extra core current, Q8 reached 3.00228 V in the conservative sweep and 3.01613 V for the observed write. SRAM current was unchanged.

**Q1 with 10% extra core current.** The conservative sweep still falls 4.77 mV below the floor in one of 32 peak cases. It pairs an early SRAM bank 2 read with the peak FP window at cycle 460. The captured controls showed five bank 0 writes there. The minimum with those commands was 3.02317 V. In 1,523 captured cycles, none of the 243 bank 2 reads coincided with an active FP payload clock. The busiest window containing a bank 2 read (cycle 429) passed all 32 stress combinations with a minimum of 3.03300 V. That window mixes reads and writes.

**Reachability.** The [unbounded induction proof](../../verification/formal/fp32_bank2_phase.sv) in `make formal-bank2-phase` excludes a bank 2 read on **any** FP payload clock edge in the gated RTL. It checks the SRAM select and write controls after the falling-edge launch, including requests accepted one cycle earlier. During compute the host can use only the inactive weight bank. At the last MAC, seven activation words have been consumed and the eighth must already be buffered. All eight reads have therefore been requested, leaving no new read to land on the first scaling edge.

The recorded window has five FP rises. Removing only its four impossible bank 2 read combinations from the comparison leaves 28 modeled peak cases at or above **3.01230 V**. This is a minimum over those cases, not a universal voltage bound. The raw 2.99523 V simulation and its failing status remain intact. The proof covers digital scheduling and does not bound analog transients, other switching patterns or modeling error.

The comparison data are in `build/asic/profile2-warm-reset/qualification/summary.json`. The `power` subdirectory holds the activity records, VCDs and complete voltage cases. For the earlier matched clock-on/off study and metadata-only experiment, see `build/asic/rev3-qualification/hotpatch/candidate-comparison.json` and `build/asic/profile2-gated/qualification/summary.json`. The production RTL uses the seven-bit fix. The earlier descriptor split was never routed.

### Startup and equivalence

This first run of the [verification targets](../../verification/README.md) used the original warm-reset layout. The original reports are under `build/verification/phase1/`. The updated bridge tests, GDS and board replay are under `build/verification/phase2/`. The powered netlist starts with SHA-256 `d87855b35107`.

- **Logic.** ABC proved the same next data, clocks and edge polarities for 4,802 registers, including the signals at all 16 SRAM interfaces and the pads. The powered export matched the signal and supply connections of 138,932 instances. A deliberately misclocked scaler register failed at its clock output. The proof assumes matching initial state and shared macro outputs. It uses the production Yosys arithmetic lowering. An optional comparison using a different multiplier decomposition timed out. Macro internals and physical delays require separate checks.
- **Boot and recovery.** Across 32 randomized RTL boots, 4,096 scenarios returned 540,384 exact bytes. Four-state RTL and routed gates each passed five pin-level cases, including a fresh computation after interruption. The Penzai bridge recovered from clock-lock and power-good loss during a write, MAC, scaling and a stalled read. Clock-lock recovery included a processor-side reset and clock realignment. The integrated bridge also passed software reset during each of those four operations. Each of the 12 interruptions was followed by two checked computations. The simulated supply rails stayed up throughout.
- **Reset release.** With four full reset clocks and four settling clocks, only the first synchronizer stage can capture the rising pin directly. Without that condition the unmasked setup check reaches −2.985 ns with the actual channel. Worst setup and hold were +38.547 and +0.169 ns between stages, and +13.298 and +0.648 ns from the second stage into the core. The FPGA package to reset pad output must take at most 23.213 ns including a 1 ns reserve in the budget. The original neighboring-channel estimate was +12.586 ns setup and +8.361 ns hold. Use the routed reset results below for the updated host.
- **Controlled clock stop.** The old bridge shortened six of twelve final high pulses to 9 or 19 ns. With the integrated [host](../../hardware/targets/kr260-host/rtl/stream_link_host.sv) and matching Penzai AXI bridge, CTRL values 0, 1 and 3 each preserve a 23 ns final high at all four request phases in digital simulation. Warm reset restarts after 111 ns from acceptance. All 296 staggered writes and 1,320 pulses passed, including response stalls. The largest additional wait was 30 ns while running and 50 ns during startup. See `phase2/guard/reset/stop/stop.json` and `phase2/guard/traffic.log` under `build/verification/`. Unexpected power or lock loss can still interrupt a pulse.

### Warm-reset physical checks

The filled warm-reset control is `build/verification/phase2/physical/backend-final/final/gds/chip_top.gds` (SHA-256 starts with `3f6337537230`). It uses the same warm-reset ODB, DEF, netlists, SDC and extracted parasitics as the startup review. None of the five layout views changed. This is a local candidate and has no assigned shuttle ID.

- **Stock flow.** All 19 stages completed. XOR, antenna, density, Magic and KLayout DRC, overlap and LVS counts were zero. The stock DEF-based comparison matched 35,906 reduced devices and 34,621 nets. Coverage was 13 antenna decks, one density deck and 162 DRC decks. See `physical/verified-backend.json` under `build/verification/phase2/`.
- **Independent checks.** All 16 external supply contacts resolved to four separate networks. All 304,608 marked supply sites connected to the expected network, including every SRAM and I/O site checked. Direct GDS extraction still needs the [local Magic diagnostic](#additional-gds-extraction-check). With that correction and source/drain normalization for 12 mirrored properties, the comparison uniquely matched 35,655 reduced devices and 34,621 nets. Only fill5 and fill10 were black boxes. Five pinless artwork cells were checked separately. See `physical/verified-direct.json` and `physical/power-pins.json`. Keep the stock extraction limitation visible.
- **Shuttle screen.** Pinned wafer.space precheck 1.8.2 passed 17/17 stages with ID `00000001`. All 176 decks completed. The exported geometry matched the stamped hierarchy. The parallel run resumed from the original stage 14 with the input state and 106 step files verified byte for byte. The uninterrupted serial run also passed all 17 stages and all 176 decks. The two exports have identical geometry and hierarchy. Only timestamps differ. See `physical/{precheck182,precheck182-parallel}/verified.json` and `physical/exports.json`. Both checks used the placeholder ID.

### Fanout repair

The follow-up layout in `build/verification/phase3/electrical/branch` keeps the nine-load rule. Three standard buffers split long data branches. An unused sibling clock buffer takes the distant falling-edge register on the same clock level. One diode moved and 40 surplus diodes were removed. Check the [route-specific repair](../../hardware/targets/gf180-asic/profile2-fp32/repair_fanout.py) against the original work using the ODB and SDC digests before replaying it.

The saved layout has zero native routing, antenna or fanout errors. VDD, VSS, DVDD and DVSS are connected. All nine 25 MHz corners pass with at least +7.124 ns setup and +49.5 ps hold. Clock-gate setup and hold are +11.32 and +1.325 ns. Minimum pulse slack is +10.605 ns. The library output transition check remains open.

ABC matched the RTL, synthesis and routed logic across 4,802 registers and 16 SRAMs. The powered one- and two-chip tests, startup, Penzai bridge and all 12 combinations of interruption and state passed on powered netlist `6ccbf366…`. See `build/verification/phase3/gates`.

The [replay](../../hardware/targets/gf180-asic/profile2-fp32/repair_fanout.py) reproduced all five saved views byte for byte. The independent connectivity comparison found only three added buffers, 40 removed protection diodes and 15 changed pin connections on existing logic. No clock depth changed. The new register clock had the same parent and buffer drive as the old one. The tightest of the four focused timing corners had +12.78 ns setup and +22.80 ns hold from that register to SRAM. See `build/verification/phase3/audit`.

The repaired route and the guarded Penzai image passed 1,584 steady and 1,584 reset-inclusive timing cases. Steady forward setup/hold were +8.148/+6.688 ns and return setup/hold were +6.568/+6.157 ns. Reset-inclusive return setup was +0.757 ns. High and low phase margins were +1.193 and +1.445 ns. Controlled reset left +8.134 ns hold after the last edge and +67.247 ns before restart. Release setup and hold were +12.241/+8.480 ns. The nine extracted reset loads and the extracted reset pad matched the original exactly, so the same R67 waveforms were rechecked for the new GDS. See `build/verification/phase3/final/{link,reset,reset-channel}`.

At 5 ps, the four warm-reset windows reached 3.04815, 3.05503, 3.05557 and 3.05556 V. With 10% extra core current Q8 reached 3.00262 V. Q1 reached 2.99554 V in the artificial combination of an early bank 2 read with five consecutive FP clock edges. The unbounded bank-phase proof and cover passed again. The recorded peak wrote bank 0 on all five cycles. Of the 32 peak combinations, the other 28 after excluding the four impossible read overlaps reached at least 3.01276 V. The busiest five-cycle window containing a real bank 2 read reached 3.03335 V with the same current uplift. These are model sensitivities. They do not cover all possible traffic, package or supply variations.

### Repaired layout checks

The development build is `build/asic/profile2-fanout`. Its filled layout is `backend-final/final/gds/chip_top.gds` (SHA-256 `641edfec944fa90b20a4822013bb64e41b2e51ec824438869e42c142be0f27bd`). Keep the old warm-reset control for the [replay](../../hardware/targets/gf180-asic/README.md#choose-a-layout).

- **Physical verification.** All 19 backend stages passed. The stock DEF-based comparison matched 35,869 reduced devices and 34,624 nets. All 176 KLayout decks ran. Magic and KLayout DRC, density, antenna, overlap and XOR were clean. All 304,546 supply sites checked had the expected connectivity through the 16 supply contacts.
- **Independent extraction.** Stock Magic still misses the output transistor fingers in the isolated pad test. The [direct GDS diagnostic](#additional-gds-extraction-check) matched 35,618 reduced devices and 34,624 nets after a local rule-order correction and normalization of 12 mirrored source/drain properties. Only fill5 and fill10 were black boxes. This extra comparison depends on those corrections. The stock backend ran with the pinned tools.
- **Shuttle precheck.** Version 1.8.2 passed all 17 stages and all 176 decks in a single run. The independently checked stamped layout and export had identical hierarchy and geometry. The pre-stamp comparison allowed only the four designated mark cells and the expected dummy-fill layer mapping. The ID was `00000001`. Repeat with the assigned ID before submission.
- **Voltage.** At nominal modeled current all 512 compute cases across eight workloads stayed at or above 3.01106 V. The 128 reset cases across four windows stayed at or above 3.04814 V. Each count includes both the busy and peak simulations. The narrowest remaining stress margin is 2.62 mV for Q8 at 10% extra core current. The raw Q1 failure and its reachability check are recorded above.

The combined results are in `build/verification/phase3/summary.json`. Run `python3 build/verification/phase3/receipt.py` with the saved runs and matching Penzai checkout to verify the file hashes and rebuild the summary. The report records the output-pad failure and retains all 832 voltage cases in the underlying run reports, including the unreachable Q1 failure.

### Original warm-reset fanout review

The original [nine-corner review](../../hardware/targets/gf180-asic/profile2-fp32/fanout_review.py) counted 334 physical loads on all 32 flagged nets, with 258 functional loads and 76 antenna diodes. Five drivers are on clock branches. Physical fanout ranges from 10 to 13. Functional fanout never exceeds the project target of nine. The library has no separate maximum fanout on these cells.

With all loads retained, paths involving these drivers had at least +12.040 ns setup, +133.1 ps hold and +100.3 ps slew margin. Explicit capacitance checks have at least +0.145 pF margin. One mux (`_38815_/Y`) lacks an explicit limit at SS and FF. Its highest measured load was 0.2892 pF, within the tabulated ranges ending at 0.493 and 0.777 pF. Table coverage is a diagnostic only. Those 32 flags apply to the original route only. See `build/asic/profile2-warm-reset/candidate/fanout/fanout.json`.

### Output pads

The design uses `gf180mcu_ocd_io__bi_24t` in fast mode. Core-side slew passes. All 11 physical outputs exceed 1 ns in the slow corner even with no external capacitance. Under the retained board loads, OpenROAD 26Q4 reports 5.028 ns including output-enable paths, or 4.979 ns holding enable steady. Total capacitance stays below 20.814 pF against 50 pF. Some input ramps fall below the table’s first 80 ps row.

The I/O cell's Liberty definition is identical between PDKs. The new aggregate slew includes slow-mode arcs even though SL is tied low. On return bit 7, omitting just those arcs in a disposable diagnostic copy restored 2.817 ns and 2.783 ns respectively. The checked data-path delay stayed at 6.737 ns. The official report retains the unmodified library and its violations. See `build/asic/rev3-qualification/hotpatch/pad-delta/summary.json`.

The dual-supply library [documents inherited timing tables](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/blob/main/TODO#L9-L15). The earlier extraction and the rule-order diagnostic both matched the pad schematic. The local Magic compatibility fix now reproduces the pad comparison. At 2.97 V and 125 °C with 17.1 pF, the capacitance-only simulation gives 3.004 ns rise and 2.441 ns fall. The standalone unloaded fall takes 1.060 ns. The unloaded rise failed to converge. The fast-mode slow-corner rise table starts at 1.169 ns even at zero external load, already above 1 ns. For the 11 retained loads the extracted pad at SS gives 2.362–3.003 ns rise and 1.957–2.440 ns fall. The 297 unmodified-library sweep entries were unchanged. The [review](../../hardware/targets/gf180-asic/profile2-fp32/pad_load_review.py) now checks actual control settings and reports fast-mode bounds alongside the raw readings. Resolve the applicable limit with the library owner or qualified characterization. No exemption has been applied. See `build/asic/profile2-gated/qualification/pad/summary.json` for the evidence and draft question.

**At the actual receivers.** The repaired route was screened on the 11 paths from the extracted ASIC pad through the bond, wafer.space carrier, socket and motherboard to U1/U2. Each used its own routed input ramp bounds and the corresponding SN74LVC541A TSSOP pin model. All 66 paired cases had a single transition per edge at 0.8, 1.5 and 2.0 V at the pin and modeled receiver die. The longest 0.8–2.0 V interval was 1.088 ns. The pins ranged from −0.294 to 3.798 V. The worst pad 10–90% transition was **3.137 ns**. This provides evidence for logic reception and leaves the 1 ns library limit unresolved.

Each case ran at 5 and 2.5 ps. Five of the 132 transients stopped late with a timestep error. Stock ngspice Gear integration completed those five with the same circuit and stimulus. The maximum pointwise difference on the common interval was 0.239 mV. Between step sizes the maximum threshold-time difference was 0.074 ps and the maximum change in extrema was 0.135 mV. These are single-switching data edges with output enable asserted, ideal rails and modeled interconnect. They exclude enable changes, simultaneous switching and the ribbon after U2. Scripts, raw failures, retries and summary are in `build/verification/phase3/final/returns`.

## System and release checks

- The Penzai bridge defaults off. CTRL bit 1 requests enable, bit 0 resets. A 100 MHz MMCM uses paired +1/+4 ns launches and 140 acknowledged phase steps to reach +7.5 ns sampling. Each 40 ns link period has nominal 23 ns high and 17 ns low. Wait for four link rises in reset and four more after release before using return data. Keep the motherboard physically disarmed when changing images.
- The powered AXI-to-ASIC replay passed 213 transmitted words and 341 expected return bytes using behavioral host clocks and functional channel delays.
### Guarded KR260 bridge

Use the matching Waferspace and Penzai sources together. The local Vivado 2025.2.1 f100 run is under `build/verification/phase2/guard/bridge/` (checkpoint `e4a454ac8eec…`). All 2,510 nets routed, all 54 pin assignments matched, and Vivado DRC was clean. The 12 source digests and standalone, XSA and Bootgen configurations matched. The shifted FPGA setup and hold margins were **+1.580 and +0.007 ns**. The tightest hold path is inside the AXI interconnect. Recheck any new implementation. The image has not been deployed.

At 25 MHz the guarded host and original filled warm-reset ASIC passed all 1,584 steady and 1,584 reset-inclusive link cases. Forward setup/hold were +8.167/+6.684 ns. Return setup/hold were +6.563/+6.159 ns. Reset-inclusive return setup was **+0.755 ns**. High/low margins were +1.199/+1.441 ns after the reserve. Keep the four settling clocks. See `guard/link/bridge-review.json` under `build/verification/phase2/`. These are single-signal timing checks.

The [routed reset check](../../hardware/targets/kr260-host/README.md#check-software-reset-on-a-routed-penzai-bridge) covers software CTRL = 3 with power, lock and the external buffers maintained. Both clock launch registers clear at least 6.867 ns after the final falling decision and 7.707 ns before the next potential rise. The synchronous CTRL-to-reset-register path passed at +6.140 ns setup and +0.341 ns hold. The clock stop, 10 ns delay to reset and 111 ns restart were checked separately in digital simulation. The delay leaves the steady link rate and startup clock count unchanged.

| R67 | Hold after final edge | Setup before restart | Release setup / hold |
| --- | ---: | ---: | ---: |
| Original 0 Ω | +6.735 ns | +68.662 ns | +12.337 / +8.159 ns |
| Earlier 39 Ω | +8.130 ns | +67.267 ns | +12.246 / +8.469 ns |

The checks include a 1 ns reserve, both FPGA timing corners and nine ASIC corners. See `build/verification/phase2/guard/reset/{as-routed,r39}/controlled-assertion.json`. The timing result assumes one receiver transition. Review the analog limits below separately. Hard disarm, loss of lock and a collapsing supply do not follow the controlled sequence.

### Reset channel

The [routed reset model](../../hardware/boards/sim/README.md#warm-reset-channel) follows AG14 through a 300 mm ribbon, J21.7, U8, R67, J1.7 and the CoB to the extracted ASIC input. The original 0 Ω part produced up to 950 mV of overshoot or undershoot in the fast simulation. The modeled receiver output switched once, but the input excursion failed the ±300 mV engineering screen.

**Earlier prototype.** This comparison used 39 Ω ±1%, 25 ppm/°C at R67. See [prototype checks](#prototype-checks) for the fitted part. The pull-down is unchanged. No capacitor was added. All 27 maximum-RC combinations of die corner, passive assumptions and resistor tolerance had one receiver transition per edge and no repeat crossings at 0.8, 1.5 or 2.0 V. Peak excursion reached 282 mV. A slow rising edge crossed 70% of supply more than once, with the dip reaching 2.059 V. The screening thresholds are not qualified 3.3 V limits. Confirm with hardware. The simulated 51 Ω option crossed 2.0 V again at −1%, and 56 Ω at +1% had only 25 µV of headroom in one case. See `build/verification/phase2/reset-channel/{summary,summary-R39,sensitivity-R39,tolerance-R39}.json`. The new assembly BOM uses C218000. The native board checks passed and the placement and fabrication geometry stayed unchanged. At the fitted value, peak undershoot and overshoot were 230 and 270 mV. Sweeping five resistance values from 38.5 to 39.5 Ω across three drivers and three passive assumptions gave 45 cases and 90 edges. The worst excursion was 285.16 mV against a 300 mV engineering screen. The five slow-corner 70% recrossings stayed above 2.056 V after the first fixed 2.0 V crossing. The receiver changed state once per edge. Review remains open at the pin. See `build/verification/phase3/reset-channel/tolerance-R39.json`.

**Why the extra clock matters.** The first low-phase stop fixed truncated clock pulses. Its earliest reset assertion still missed the latest falling-edge SRAM enable hold check by 2.451 ns with 0 Ω and 1.056 ns with 39 Ω, including a 1 ns reserve. This pairs independent launch and buffer delay bounds. It is a timing risk in the model, not an observed memory failure. The follow-up host waits one 100 MHz clock before asserting warm reset and leaves the restart and release phases unchanged. Disarm still isolates immediately. See `build/verification/phase2/reset/{as-routed,r39}/controlled-assertion.json` for the original comparison.

### Previous host comparison

- **Low-phase stop comparison.** The first f100 build routed all 2,510 nets, matched all 54 pin assignments and passed Vivado DRC. Worst internal setup and hold after the sampler shift were +1.565 ns and +0.019 ns. All 12 source hashes, the standalone bitstream, XSA and Bootgen payload were checked. The image remains local under `build/verification/phase2/bridge/`. No KR260 was programmed.
- **Low-phase link comparison.** The first host and filled warm-reset layout passed 1,584 steady and 1,584 reset-inclusive cases. At 25 MHz, steady forward setup/hold were +8.265/+6.342 ns and return setup/hold were +6.401/+6.293 ns. Including reset reduces return setup to **+0.593 ns**. High and low margins were +1.115/+1.400 ns after the 1 ns reserve. Keep the four settling clocks. The 165 pad sensitivity cases used the new GDS. Replaying the earlier Penzai timing on this extraction reproduced the previous warm-reset margins. See `build/verification/phase2/link/bridge-review.json` and `build/verification/phase2/control/`. The link timing model excludes simultaneous switching on the ribbon.

- The **previous** Penzai bridge built under Vivado 2025.2.1 with the normal `./build.sh --target asic-bridge f100` wrapper. All 54 pins matched. All 2,504 routable nets were routed with zero DRC errors. Including the adverse phase shift, the limiting FPGA setup and hold slacks are +1.656 ns and +0.020 ns. The XSA bitstream and boot image match the standalone configuration. See `build/asic/rev3-qualification/bridge-export.json`.
- With that earlier routed Penzai bridge, each layout passed all 1,584 steady and 1,584 reset-inclusive link cases. Results below are margins in ns. The high and low phase margins include the 1 ns reserve. The phase check includes the separate clock-gate group at all nine gated corners.

| Layout | Forward setup / hold | Return setup / hold | Return setup including reset | High / low |
|---|---:|---:|---:|---:|
| Saved GDS control | +5.453 / +7.818 | +6.660 / +5.801 | +1.421 | +1.148 / +1.385 |
| Earlier gated route | +8.056 / +6.683 | +6.749 / +6.139 | +0.940 | +1.368 / +1.297 |
| Warm-reset route | +8.059 / +6.681 | +6.745 / +6.140 | +0.937 | +1.370 / +1.295 |

Each layout uses its own SPEF and 165 pad sensitivity simulations with retained PCB channels. The two gated replays use the verified pad extracted from the saved GDS. The PDK master matched on 32 nonempty layers. Repeat from the final gated GDS. The screen assumes ideal pad supplies and excludes full-bus simultaneous switching and IRQ. The output slew rule and supply voltage require separate checks. See `build/asic/profile2-warm-reset/qualification/link-gated-pre-gds/bridge-review.json` and the earlier `build/asic/profile2-gated/qualification/{link-saved,link-gated-pre-gds}/bridge-review.json`.

### Board and release issues

- The November 27 FPGA exerciser is a different host. Its steady-state checks pass, but reset-inclusive return setup is −1.177 ns on the control, −1.688 ns on the earlier gated route and −1.691 ns on the warm-reset route. Keep the startup wait. The table uses the previous Penzai host.
- Keep the November 27 reference frozen. Use the assigned project ID for the final precheck and verify the stamped export before submission. No board was programmed.

### Polling motherboard and KR260

The revised [motherboard](../../hardware/boards/README.md) uses the stock 300 mm ribbon without an adapter. R97 remains on the ASIC side. U2 pin 16 is open. R80 and its stub are gone. R126 pulls J21.11 down with 2.2 kΩ. R127–R129 and C9–C11 damp D17–D19 at U6 with three series 33 Ω / 33 pF branches to ground. The [host](../../hardware/targets/kr260-host/README.md) polls status and holds AB14 low at 4 mA SLOW. **Never load that image with R80 fitted.** Keep DISARM through configuration, then use four reset clocks followed by four settling clocks.

The December 5 simulation uses KiCad copper, the fanout-repaired die and the routed Penzai bridge. All 314 four-wire cases, eight bursts, 36 output-enable cases and 16 additional package-inductance cases passed their screens. The worst modeled AB14 clamp current fell from 28.53 mA on the earlier board to 4.38 mA in traffic. The enable sweep reached 7.75 mA against the 10 mA screen. Quiet data retained 126 mV. U6 reached −0.625 V briefly, outside its normal DC range. Its 2.80 mA modeled negative clamp current is below the 50 mA absolute limit. Check the transients on the bench.

| 25 MHz screen | Setup | Hold |
| --- | ---: | ---: |
| FPGA internal timing with shifted sampler | +1.493 ns | +0.012 ns |
| Host to ASIC, including RC penalties | +1.638 ns | +6.556 ns |
| ASIC to host, steady transfers | +6.520 ns | +6.199 ns |
| ASIC to host, including reset release | +0.709 ns | +6.199 ns |

The link review covers both FPGA corners and nine ASIC corners. The forward estimate subtracts the worst extra U6 input delay for each edge in 112 matched old/new cases. A further 48 combinations of resistor, capacitor, launch skew and 280–320 mm cable on the two limiting D19 patterns retained at least +1.266 ns setup. The model assumes fixed supplies and retains the previous U6 propagation bounds. The [reset waveform](#reset-channel) is unchanged, including the slow-corner 70% crossing warning. The receiver still switches once. No physical board was programmed or measured.

The local evidence is in `build/verification/irq-route/`. See `summary.json`, `bridge/verified.json`, `link/poll-adjusted-paths.json` and `reset/as-routed/controlled-assertion.json`. The earlier R80 and adapter experiments are historical comparisons.

### Separate Penzai regression

The earlier 41 non-formal CTest entries passed. The Penzai runner now invokes each SymbiYosys task in the right directory with a separate output directory. The attention harness tracks the current address and K-load events. All 21 formal tasks in five suites passed, along with four lint checks and five attention simulations. This repair changed verification and build files only. The ASIC bridge excludes the FPGA attention kernel.

The 169 unbounded controller assertions use a single reduced command with abstract fixed-latency arithmetic. The 256-cycle watchdog applies only to that model. The full 8×8 proof checks query load order, stalls and addresses. The simulations exercise the real datapath. The installed tools ran the tests. The Nix shell change was syntax-checked only. See `build/verification/phase3/penzai/results.json` for scope, logs and file hashes.

## Reproduce

### Historical fanout repair

To reproduce the repair on the exact saved warm-reset database, use a fresh output directory. This physical change is specific to that database. A new synthesis or placement requires a fresh review.

```sh
flow=hardware/targets/gf180-asic/profile2-fp32
source_build=build/asic/profile2-warm-reset
new_layout=build/verification/fanout-repeat
python3 "$flow/repair_fanout.py" --build "$source_build" --out "$new_layout"
make signoff-profile2 PROFILE2_BUILD="$source_build" PROFILE2_LAYOUT="$new_layout"
```

### Comparison builds

Enter `nix develop` and use `make clone-pdk` to install the pinned PDK. Check out precheck tag `1.8.2` at `artifacts/precheck-1.8.2` or set `WS_PRECHECK` to its script. The guard checks the pinned inputs, a real Magic import and the special layers, including FuseWindow_D (96/1) and POLYFUSE (220/0).

Use a fresh directory for every new implementation or recheck. To repeat the frozen-layout comparison, copy only the five physical and netlist files. This keeps the original routing databases and old signoff evidence intact. The strict electrical and rail commands each return nonzero for known limits on the saved layout.

```sh
make check test-phase-gates
flow=hardware/targets/gf180-asic/profile2-fp32
saved=build/asic/profile2-rev3
: "${new_run:?Set a fresh output directory}"
mkdir -p "$new_run/eco-final"
cp "$saved"/eco-final/chip_top.{odb,def,nl.v,pnl.v,sdc} "$new_run/eco-final/"
python3 "$flow/implement.py" --no-phase-gates --configure-only --out "$new_run"
make precheck-profile2 PROFILE2_BUILD="$saved" WS_OUT="$new_run/precheck" WS_ID=00000001
make signoff-profile2 PROFILE2_BUILD="$new_run"
make ir-profile2 PROFILE2_BUILD="$new_run"
```

For a new implementation, set `gated` to a fresh directory and use `python3 "$flow/implement.py" --phase-gates --out "$gated"` in its own fresh directory and then `make eco-profile2 PROFILE2_BUILD="$gated"`. Run `python3 "$flow/phase_gate_review.py" --build "$gated"` on the extracted result. This checks both sides of each enable register and minimum high and low pulses at every clock pin across nine corners. For power, run `"$flow/study-python" "$flow/transient_ir_check.py" --build "$gated" --step-ps 10 --refine-zones --first-cycle 1252 --out "$gated/on"`. Repeat with `--force-clocks-on` in a different output directory for the control, and at 5 ps to check convergence. For the selected layout, set `gated=build/asic/profile2-fanout` and pass `--layout "$gated/candidate"` to the gate and voltage tools with fresh output directories. Confirm the actual peak in `activity.json` if the workload or netlist changes.

Use a fresh output directory for each case. Repeat the following reset command with offsets 0 through 3. For the conservative Q1 peak, replace the workload and offset with `--workload q1 --core-current-scale 1.10`. Add `--first-cycle 429` for the read-heavy comparison on this netlist. The tool returns nonzero for results below 3 V.

```sh
: "${new_run:?Set a fresh output directory}"
flow=hardware/targets/gf180-asic/profile2-fp32
gated=build/asic/profile2-fanout
"$flow/study-python" "$flow/transient_ir_check.py" --build "$gated" --layout "$gated/candidate" \
    --step-ps 5 --refine-zones --as-placed-only --out "$new_run/reset" --workload warm-reset --first-cycle 0
```

For the board replay, use fresh output directories and the Penzai bridge run that contains the post-route Vivado reports. The following reproduces the saved GDS control with the pinned PDK. The verifier checks both the SPICE library and the corner-model hash against the pad extraction receipt. For the repaired layout, set `saved=build/asic/profile2-fanout`. To replay the original warm-reset control, set `saved=build/verification/phase2/inputs`. Use the [routed reset procedure](../../hardware/targets/kr260-host/README.md#check-software-reset-on-a-routed-penzai-bridge) for the updated host.

```sh
: "${new_run:?Set a fresh output directory}" "${bridge_run:?Set the routed bridge directory}"
flow=hardware/targets/gf180-asic/profile2-fp32
saved=build/asic/profile2-rev3
python3 "$flow/pad_pex.py" --build "$saved" --output "$new_run/pad"
python3 hardware/boards/sim/link/rev3.py --build "$saved" --pad-pex "$new_run/pad" --output "$new_run/link"
python3 hardware/targets/kr260-host/bridge_review.py "$bridge_run" "$new_run/link"
```
