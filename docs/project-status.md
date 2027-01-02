# Engineering limits

Shohin is a lab prototype awaiting silicon. The results below come from
simulation and layout checks. They cover the [submitted chip](../releases/gf180mcu/README.md),
[Shohin carrier](../hardware/boards/shohin/README.md) and
[KR260 bridge](../hardware/targets/kr260-host/README.md).

| Question | Evidence | Remaining work |
| --- | --- | --- |
| Does the layout match the RTL? | Reproduced synthesis, routed equivalence, powered gate simulations and independent layout extraction | Run the [first-silicon diagnostic](../verification/silicon/README.md) on the assembled hardware |
| Does the chip meet 25 MHz? | Nine timing corners passed. Minimum routed margins were +1.312 ns setup and +80.5 ps hold. See the [additional hold stress test](../releases/gf180mcu/README.md#timing-and-io). | Measure the forwarded clock, return timing and settling through the actual connector |
| How close are the [return pads](../verification/electrical/pads/README.md) to their limit? | All 11 passed. The slowest modeled rise was 4.979 ns, leaving **21 ps** against the 5 ns limit | Measure the return edges on the assembled carrier, especially data bit 7 |
| Should weight uploads overlap computation? | In the [INT8 stress test](../verification/electrical/power/README.md), waiting before the next upload improved the minimum modeled core margin from 3.2 to 29.3 mV at a cost of 5.04 µs | Keep uploads separate from computation. Measure both rails under load. The simulated windows cannot establish a worst case for every workload. |
| Did layout checks pass? | The [manufacturing record](../releases/gf180mcu/README.md#circuit-and-layout-checks) lists the completed checks and the accepted bond-pad finding | Match the [layout hashes](../releases/gf180mcu/README.md#manufacturing-input) to the file under review |

## First power-up

1. **Check the pinout with power off.** The [carrier socket](../hardware/boards/shohin/README.md#where-the-power-goes) supplies five core contacts (VDD) and three I/O contacts (DVDD). Modules with only three core contacts fit the socket but have incompatible wiring. Never join the supplies or use the single-supply fixture. Leave the module out for the [dummy-load tests](../hardware/boards/shohin/schematic.md#first-power-up-without-the-cob).
2. **Check both supplies.** At the [sense points](../hardware/boards/shohin/assembly.md#hand-assembly-and-first-power), target 3.4002 V core ±0.20% and 3.3741 V I/O ±0.25% including all DC errors. Actual package impedance and the effective capacitance of the nominal 1 µF module capacitors remain uncertain.
3. **Start at 12.5 MHz.** Follow the [bench sequence](../hardware/boards/shohin/host.md#bench-checks) with the `shohin-bringup` FPGA image, controlled reset and one compute row. Wait for each job to finish before uploading the next weights.
4. **Evaluate 25 MHz** only after measuring both rails under load and checking idle, reset and signal settling. Both FPGA images passed offline checks. The [carrier timing study](../verification/boards/README.md#what-the-margins-mean) leaves **0.333 ns** of high-pulse margin at 25 MHz with the 85 °C buffer limits. The 125 °C stress test fails at full rate. Measure actual operating temperatures.
