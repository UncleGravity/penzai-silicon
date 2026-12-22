# Engineering limits

[Shohin P4](../releases/gf180mcu/README.md) is the reference for the RTL, layout, [carrier](../hardware/boards/shohin/README.md) and [KR260 host](../hardware/targets/kr260-host/README.md). This is a lab prototype. Silicon measurements are pending. Confirm the manufacturing file by SHA-256 before pairing hardware.

| Question | Evidence | Remaining work |
| --- | --- | --- |
| Does the die match the RTL? | Reproduced synthesis, routed equivalence, powered gate simulations and independent layout extraction | Run the [first-silicon diagnostic](../verification/silicon/README.md) on the assembled hardware |
| Does the die meet 25 MHz? | Nine corners passed. Minimum routed setup was +1.312 ns and hold was +80.5 ps | Measure the forwarded clock, return timing and settling through the actual connector |
| How close are the [return pads](../verification/electrical/pads/README.md) to their limit? | All 11 passed. The slowest modeled rise was 4.979 ns, leaving **21 ps** against the 5 ns limit | Measure the return edges on the assembled carrier, especially data bit 7 |
| Is the supply adequate? | The [power replay](../verification/electrical/power/README.md) compares serialized transfers and deliberate overlap. On the Q8 stress tile, waiting before the next upload improved the worst modeled core margin from 3.2 to 29.3 mV for 5.04 µs of added time | Measure both rails under load. Selected windows and package estimates cannot establish a worst case for every workload |
| Did layout checks pass? | The [manufacturing record](../releases/gf180mcu/README.md) lists the completed checks and the exact accepted bond-pad finding | Confirm the portal checks against the same compressed digest |

## First power-up

Check for **five VDD contacts and three DVDD contacts**. Never use the three-pair board or tie the rails together. Target 3.4002 V core and 3.3741 V I/O. Aim for total DC errors within ±0.20% and ±0.25% respectively at the sense points. Actual package impedance and the effective capacitance of the nominal 1 µF CoB capacitors remain uncertain.

Start with the four-group **12.5 MHz** bridge, one row, controlled reset and separate transfers. Move to the centered **25 MHz** profile only after measuring both supplies and verifying idle and reset behavior. Both FPGA images passed offline checks. The final supply settings leave 0.419 ns of modeled clock margin at 25 MHz with the 85 °C buffer limits. The 125 °C screen fails at full rate. Test the regulator startup interlock with dummy loads before installing the CoB. The [board checks](../hardware/boards/shohin/host.md) describe the remaining bench work. Neither the model nor an FPGA simulation establishes a temperature rating.
