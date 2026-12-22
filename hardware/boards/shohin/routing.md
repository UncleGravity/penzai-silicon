# Shohin power routing

Use the [P4 pin map and lab acceptance windows](README.md#where-the-power-goes). J1.19 and J1.54 feed L4 VCORE through 0.23 mm necks and individual through vias. Their 470 nF bypass parts C42 and C45 also connect to core. L2 and L5 remain ground.

The [stored review](carrier.json) identifies the P4 extraction input. The lab trim changes three resistor values and adds a board marking. All six copper plots, both masks, both paste layers and the outline match the extracted P4 carrier after excluding generation timestamps. The copper extraction still applies. The [link timing check](host.md#link-timing) uses fresh channel simulations at the lab trim. The [coupled workload checks](../../../verification/electrical/power/README.md) cover a separate set of power cases.

## Carrier checks

- **Copper.** The two 38-branch extractions use independent 0.75 and 0.55 mesh scales. Both resistance and inductance matrices are passive. Nominal core loops from the sense point to a single J1 land and back through its paired ground measure 7.45–8.24 mΩ and 1.22–1.28 nH in the model. I/O gives 6.03–6.60 mΩ and 0.61–0.64 nH. J1.19 and J1.54 reach 1.233 and 1.218 nH respectively.
- **Input and AUX.** At 271 mA total, including 164 mA AUX, 70 °C copper drops 1.965 mV to U7, 1.711 mV to U8 and 2.436 mV to U3. At the 385 mA stress setting the worst input copper drop is 3.291 mV to U3. Cable, connector, eFuse and regulator response must be added separately.
- **Contacts.** The [socket](https://jlcpcb.com/partdetail/C19089262) and [plug](https://jlcpcb.com/partdetail/C19089236) drawings specify 0.3 A rated current and 90 mΩ maximum contact resistance. The regulator limits are 200 mA nominal each. Use the coupled replay to check individual contact currents, including ground. The copper-only model cannot predict them.
- **Host signals.** All 92 traces between active devices match the routed profile. The 138 matched IBIS runs covered each of the 36 FPGA-to-buffer and 10 buffer-to-FPGA channels at three corners. There were no repeated midpoint or clock crossings. At the fast corner the falling data on host lanes D1 and D2 crossed 0.8 V more than once at the buffer pins. Eleven modeled buffer inputs showed this rebound. A 5 ps recheck peaked at 0.810 V on the package and 0.825 V in the receiver, settling across 0.8 V in less than 0.94 ns. A separate 276-case screen paired ±1% series and snubber variations with 0.2 and 0.5 pF bias capacitance. Seven host-to-buffer pin traces and 23 receiver model traces recrossed 0.8 V. At the finer step their worst rebounds were 0.815 and 0.831 V respectively. Verify that the receiver treats this as a single edge on hardware. All 414 cases crossed the midpoint once per edge. Check data settling on the assembled unit.

### Signal margin

The 126 buffer-to-chip and 75 chip-to-buffer cases used the routed P4 loads
and the final rail settings. Every tested edge crossed the timing threshold
once. The separate [5 ns output-pad check](../../../verification/electrical/pads/README.md)
still has only 21 ps to spare.

On the host side, varying driver and trace corners independently and
shifting the ground reference by up to 20 mV tightened the clock budget.
One fast falling edge rebounded to 0.801 V inside the modeled receiver.
The buffer pin rebounded to 0.769 V and never crossed 0.8 V again.
Keep the damping. Check for extra pulses on both sides of the clock
buffer and verify the first return on J5.1, J5.2 and J6.2.

Run `make pcb-check` for the native checks and the source-bound [carrier summary](carrier.json). These checks do not imply that the assembled regulators are stable or that die voltage and link timing pass.
