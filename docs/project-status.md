# Shohin V1 verification

These results belong to **Mask 05**. For V2, see the [routed timing and load checks](../verification/benchmarks/systolic/paired/physical/CLOSURE.md) and the [two-row benchmark](../verification/benchmarks/systolic/paired/README.md). V2 is an engineering candidate.

**Shohin meets 25 MHz in the routed timing model.** The physical design and manufacturing file have been prepared. There are no measurements from fabricated chips or assembled prototype boards yet.

Three details matter when using the results.

1. **Timing depends on the host.** The bridge must use the reviewed clock shape and reset sequence. The smallest internal hold margin is 53.9 ps.
2. **The supply margin is narrow.** The lowest modeled logic voltage is about 10 mV above the 3.0 V floor in the low-source write test. Supply and package assumptions still need bench confirmation.
3. **The layout review includes an explicit exception.** All 17 official precheck stages completed. The owner accepted 28,419 Magic warnings confined to 72 stock bond pads. The stricter zero-finding check still reports them. The [release record](../releases/profile2-rev3-lean-2026-12-11/README.md#accepted-bond-pad-warnings) limits that decision to the reviewed files.

The following results apply to the [selected layout](../releases/README.md) and the matching board and host configuration. The [first-silicon diagnostic](../verification/silicon/README.md) describes how to test the physical system.

## Verification results

| Test | Result |
| --- | --- |
| RTL and gates | 85 unit tests, 11 ASIC formal tasks, synthesis and routed equivalence, powered one- and two-chip simulations and 8,200 SiLU vectors passed. The [base review](../releases/profile2-rev3-lean-2026-12-09/README.md) covers four and eight chips, the CPU and RTL diagnostic, Penzai, SRAM simulations, power and PCB checks. Five 4 KiB transactions sustained one input word or one returning byte per clock with no payload gaps. |
| Layout | All 19 backend stages passed with the upstream Magic correction. The official KLayout rules passed unchanged. The two independently streamed layouts matched. All 300,852 supply-pin checks passed. The [independent extraction](../verification/physical/README.md) reproduced 12 known raw source/drain property differences. After checking the individual pad masks and orienting those fingers in a scratch netlist, it matched all 34,717 devices and 33,882 nets. |
| 25 MHz timing | All nine extracted corners passed with +6.103 ns setup and +53.9 ps hold. The grounded-fill sensitivity gave +6.042 ns and +49.1 ps. The narrow hold margin warrants a fresh check after any reroute. |
| KR260 link | Active forward setup/hold +1.613/+6.582 ns, return +3.276/+6.285 ns. High/low phase margins +1.638/+1.321 ns. These margins require the controlled reset sequence. |
| Memory | The base review passed all 13 bitline cases. The complete 8,192-bit macro returned AA and 55 under 400 fF loads. The heaviest of the 128 routed outputs is 189 fF. The slow, hot read settled within 3.70 ns at a fixed 3.0 V and 3.53 ns with the captured supply. |
| Boards | The base review passed both boards through KiCad ERC, DRC, connectivity, parity and assembly checks. The 47 Ω reset resistor at R67 uses the reviewed placement. The baseline covers 154 motherboard and 52 module synchronous signal graphs. |

## Output pads

The [updated 24t library](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/pull/12) specifies 5 ns on the external PAD. All eleven returns passed the [loaded check](../verification/electrical/pads/README.md). The internal target stays at 1.5 ns. On return bit 7 the conservative timing report reaches 4.978 ns. That value matches the slow-drive table. The chip selects fast drive. The extracted pad reached 3.003 ns with the reviewed load and 3.373 ns with 20% extra load at the same input ramp. All 87 loaded simulations completed. These are ideal-supply simulations, so measure the waveform on the assembled board.

## Reset and power

Use the [polling bridge](../hardware/targets/kr260-host/README.md), 300 mm ribbon, 40 ns period, 23 ns high phase and +7.5 ns receive sampling. Keep four reset clocks and four settling clocks before traffic. One-cycle reset diagnostics still include 31 negative setup paths down to −2.640 ns and an unrestricted reset check at −5.149 ns. The powered and formal checks qualify only the controlled sequence. It leaves +37.360 ns to settle and +12.088/+8.431 ns reset release setup/hold. No global timing exception was added.

The motherboard uses **47 Ω at R67**. The reset net uses 66.7 mm of copper and five vias. The slow-corner receiver crossed its threshold cleanly. Split-supply and tolerance tests stayed within 186 mV of the rails against a 300 mV screen. In the base review, both 28-case package matrices passed the receiver and I/O screens with the revised board. The I/O rail stayed between 3.109 and 3.591 V. With the updated toolchain, five package cases reproduced the expected receiver crossings and kept the simulated I/O rail between 3.124 and 3.550 V.

The [base layout’s distributed supply study](../verification/electrical/power/lean.md) reached **3.01033 V** at the weakest logic and **3.01509 V** in SRAM during the low-source write burst using transistor-derived write currents. The high-source write reached 3.54623 V. Forcing all launches together with the older current model leaves only 0.11 mV, less than the replay discrepancy. That control provides no reliable headroom. The most loaded drawn metal-1 row reached 78.09% of its 85 °C screen. Individual contact crowding and device lifetime remain unqualified.

Two high-source pulse tests with a single equivalent core capacitor predicted a 3.641 V spike. In the distributed two-way replay of those read conditions, the core peaked at 3.534 V with D31 held high or low. The largest modeled clock input transistor gate-to-source voltage dropped from 3.6455 V to 3.5466 V. The detailed model includes the local grid and prior switching. Keep the simpler result as a warning about supply sensitivity. Check the package and delivered rail on the bench.

## Bench checks

Before ordering boards, confirm socket availability, part allocation, assembly process, orientation and panel handling. Follow the [bring-up procedure](../hardware/boards/bringup.md). Keep SW2 in DISARM during power changes and check feed drop, reset and the cable on a protected fixture. The return byte is actively driven to zero during powered reset. Connecting multiple chips requires separate receivers or an external selector.

[Verification](../verification/README.md) · [Electrical studies](../verification/electrical/README.md) · [First-silicon test](../verification/silicon/README.md)
