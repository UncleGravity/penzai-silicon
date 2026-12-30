# Engineering limits

[Shohin P4](../releases/gf180mcu/README.md) is the reference for the RTL, layout, [carrier](../hardware/boards/shohin/README.md) and [KR260 host](../hardware/targets/kr260-host/README.md). This is a lab prototype. Silicon measurements are pending. Use the [release hashes](../releases/gf180mcu/README.md#manufacturing-input) to identify the layout.

| Question | Evidence | Remaining work |
| --- | --- | --- |
| Does the die match the RTL? | Reproduced synthesis, routed equivalence, powered gate simulations and independent layout extraction | Run the [first-silicon diagnostic](../verification/silicon/README.md) on the assembled hardware |
| Does the die meet 25 MHz? | Nine corners passed. Minimum routed setup was +1.312 ns and hold was +80.5 ps | Measure the forwarded clock, return timing and settling through the actual connector |
| How close are the [return pads](../verification/electrical/pads/README.md) to their limit? | All 11 passed. The slowest modeled rise was 4.979 ns, leaving **21 ps** against the 5 ns limit | Measure the return edges on the assembled carrier, especially data bit 7 |
| Is the supply adequate? | The [power replay](../verification/electrical/power/README.md) compares serialized transfers and deliberate overlap. On the Q8 stress tile, waiting before the next upload improved the worst modeled core margin from 3.2 to 29.3 mV for 5.04 µs of added time | Measure both rails under load. Selected windows and package estimates cannot establish a worst case for every workload |
| Did layout checks pass? | The [manufacturing record](../releases/gf180mcu/README.md) lists the completed checks and the exact accepted bond-pad finding | Retain the portal checks alongside the compressed file digest |

## First power-up

1. **Check the module.** P4 has five VDD contacts and three DVDD contacts. Never use the three-pair board or tie the rails together. Leave the module out for the [dummy-load tests](../hardware/boards/shohin/schematic.md#first-power-up-without-the-cob).
2. **Check both supplies.** At the [sense points](../hardware/boards/shohin/assembly.md#hand-assembly-and-first-power), target 3.4002 V core ±0.20% and 3.3741 V I/O ±0.25% including all DC errors. Actual package impedance and the effective capacitance of the nominal 1 µF CoB capacitors remain uncertain.
3. **Start at 12.5 MHz.** Follow the [bench sequence](../hardware/boards/shohin/host.md#bench-checks) with the four-group bridge, controlled reset and one compute row. Wait for each job to finish before uploading the next weights.
4. **Evaluate 25 MHz** only after measuring both rails under load and checking idle, reset and signal settling. Both FPGA images passed offline checks. The [carrier timing study](../verification/boards/README.md#what-the-margins-mean) leaves **0.333 ns** of high-pulse margin at 25 MHz with the 85 °C buffer limits. The 125 °C screen fails at full rate. Actual operating temperatures still need measurement.
