# Engineering limits

The [manufacturing layout](../releases/gf180mcu/README.md) passed the wafer.space portal checks. Final submission is unconfirmed. The following results come from analysis and simulation. There are no measurements from fabricated silicon yet.

| Question | Evidence | Remaining work |
| --- | --- | --- |
| Does the hardware match the design? | Matching synthesized netlist, routed equivalence over 6,296 registers and 16 SRAMs, digital simulation and formal checks | Run the [same diagnostics](../verification/silicon/README.md) on real chips |
| Does the die meet 25 MHz? | Nine timing corners passed. With approximate grounded metal fill, minimum setup was +1.305 ns and hold was +80.5 ps | Check the link with the new board, actual loads, flight times and FPGA routing |
| Is the supply adequate? | A detailed write reached 3.623 V on I/O, about 7 mV below the 3.630 V model ceiling | Validate regulator tolerance, sequencing, package and bypass assumptions against the board |
| Did the layout checks pass? | Official precheck completed all 17 stages. The accepted Magic findings are limited to 72 stock bond pads | Investigate any changed geometry, rule deck or report hash |

**The KiCad motherboard in this repository is a simulation fixture.** It ties the two positive rails together. Shohin needs a new carrier with separate, closely tracking core and I/O supplies. Read the [electrical review](../verification/electrical/README.md) before choosing parts.

Start hardware testing with a verified 12.5 MHz bridge, one row and separate transfers. Check the supplied clocks, reset and rails before enabling traffic. Then exercise both rows and compare results at 25 MHz. A slower clock increases setup time. It does not fix hold violations.
