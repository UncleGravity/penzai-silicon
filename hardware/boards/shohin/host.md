# KR260 host interface

The [KR260 bridge](../../targets/kr260-host/README.md) connects through four Pmods and a 300 mm straight-through 40-way ribbon. Software polls for responses because the chip’s interrupt output stays disconnected. The KR260 and carrier share ground. USB-C on the carrier powers the buffers and chip.

## Connections

The FPGA swaps the outer write bytes to match the copper. Physical bytes 0–3 carry ASIC bytes **3, 1, 2, 0**. Keep software, CRC and readback in logical order. The [schematic](schematic.md) uses physical names D00–D31. The [pin map](host.csv) lists the FPGA port under `signal` and ASIC destination under `socket_signal`.

| KR260 → carrier | Pins in use |
| --- | --- |
| J2 → J3, J18 → J4 | ASIC data 24–31 and 8–15 respectively |
| J19 → J5 | Return byte 0–7 |
| J20 → J6 | 2 return VALID, 3 clock, 4 return READY, 5 forward VALID, 6 enable, 7 forward READY, 8 active-low power status, 11 host 3.3 V sense and status pull-up |
| J21 → J7 | ASIC data 16–23 then 0–7, reset on 7 (AG14), quiet guard on 11 (AB14) |

**Keep R80 fitted on D14.** This 47 Ω resistor is in the write data path. The FPGA drives AB14 low even in reset. With power disconnected, verify that J7.11 is isolated from J1.26, the ASIC’s active IRQ output. Connect all grounds. Leave host power contacts open except J6.11.

- J6.1 (AC12) and J7.21 (AC13) each have a 10 kΩ pull-down.
- At J1, 10 kΩ resistors pull pins 12 and 13 low and pin 23 up to VIO. Leave pins 16, 17, 20, 21, 22, 26 and 27 open.

### Fit

View the component side with the Pmods up. Pin 1 is lower right on J3–J6 (Würth 61301221021) and lower left on J7 (Würth 61204021621). The J7 notch faces J1. Fit both ribbon sockets on the same face. With the host above Shohin, exit J21 to the right. Check the stripe and pin continuity at both ends.

Dry-fit all four Pmods together **unpowered** before soldering. Verify pin 1, grounds 9/10, seating, support height and fan airflow. The [A02 fit model](placement.md#fit-and-routing-checks) at a 0.50 mm board gap leaves just 0.175 mm between the closest solids and 0.362 mm beside a 20 mm SFP accessory. The ribbon clears the fan by 12.98 mm at a 10 mm bend radius. Check the actual accessories.

## Isolation

U12–U18 are [SN74LVC541APWR](https://www.ti.com/lit/ds/symlink/sn74lvc541a.pdf) buffers on 3V3_AUX. Four send data, U12 sends clock, reset and handshake signals, U17 receives data and U18 receives both return controls. Each has a local 100 nF capacitor.

All 46 buffer inputs and 36 forward destinations have 10 kΩ pull-downs. The ten FPGA returns use **2.2 kΩ** at RN21, RN22, R141 and R142. RN1–RN22 each contain four isolated resistors. With the buffers disabled, clock rests low, reset stays asserted and the FPGA reads zeros.

U20 drives two active-low enables. **Both must be low** to connect.

1. [U19](https://www.ti.com/lit/ds/symlink/tps3808e.pdf) qualifies J6.11 and PG_ASIC for 180–420 ms, covering the required 25 ms of continuous good power. U20 drives EN_PWR_N on pin 1. U21 reports power good on J6.8 through an open-drain output pulled up to J6.11. Check status before requesting enable.
2. J6.6 defaults low through 2.2 kΩ. When the host requests enable, U20 pulls EN_HOST_N low on pin 19. Clear any pending software enable request (ARM) before setting SW1 to RUN. Keep the carrier disarmed during FPGA configuration.

[U3](https://www.ti.com/lit/ds/symlink/tps7a20.pdf) supplies up to 300 mA. The [AUX budget](routing.md#carrier-checks) is 164 mA with alternating data at 25 MHz and 199 mA under stress. At 5.15 V in, 3.2505 V out and 164 mA plus 2 mA ground allowance, U3 dissipates about 0.32 W. The DBV thermal reference predicts a 60 °C rise. Start at room temperature and measure U3 under load before testing warm.

## Damping and routing

| Path | Fitted network |
| --- | --- |
| Clock J6.3 → U12.2 | 5.1 Ω series R143 beside J6. Keep this leg on top copper. |
| J3 and J4 → buffers | 22 Ω series at contacts 1 and 2 on each header (D0/4/8/12). Other data direct. |
| J7 data and reset → buffers | 56 Ω in series with [51 pF ±1% C0G](https://jlcpcb.com/partdetail/C710654) from each receiver to ground. |
| J7.11 guard | 2.2 kΩ in parallel with a series 22 Ω and 220 pF branch to ground. |
| Forward buffers → J1 | 47 Ω series beside each driver. |
| J1 → return buffers | 68 Ω series near J1 on all ten. |
| Return buffers → Pmods | 28 Ω at R120, R128 and R138 for J5.1, J5.2 and J6.2. The other seven use 62 Ω. |

### Routed paths

Carrier track lengths exclude resistor bodies, via barrels and pull-down branches. The A02 host adds 20 Ω and 33 pF shunts to Pmod contacts 1 and 2. Probe those returns at the host, especially VALID. See [signal margin](routing.md#signal-margin).

| Signal direction | To buffer (mm) | From buffer (mm) | Vias before / after |
| --- | ---: | ---: | ---: |
| Clock · J6.3 → U12 → J1.8 | 42.56 | 20.86 | 0 / 2 |
| Reset · J7.7 → U12 → J1.7 | 39.73 | 23.75 | 1 / 2 |
| Q0 · J1.37 → U17 → J5.1 | 20.57 | 49.41 | 2 / 0 |
| Q4 · J1.33 → U17 → J5.2 | 29.22 | 43.05 | 2 / 1 |
| Return VALID · J1.28 → U18 → J6.2 | 39.62 | 38.92 | 4 / 0 |

### Receiver bias

All ten returns use LVCMOS33 in HD bank 43 with internal pulls disabled. With AUX at 3.3495 V, FPGA VCCO at 3.135 V and carrier ground 20 mV high, a stiff driver through 28 Ω leaves **6.36 mV** to the [steady input ceiling](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/Recommended-Operating-Conditions) of 3.335 V. This includes 1% resistor extremes and [15 µA leakage](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/DC-Characteristics-Over-Recommended-Operating-Conditions). Adding worst-direction resistor drift over a 65 °C change leaves 5.58 mV. A sustained offset above 25.58 mV could use up that allowance. A 3.60 V driver against 3.135 V VCCO fails the steady-high limit. Keep AUX in range even when VALID is low. The [traffic replay](../../../verification/boards/workload/replay.py) holds J5.2 high for 9,928 clocks. Lowering the clock stretches that interval.

## Link timing

The bridge reserves the whole word before launching the four physical bytes at different phases. This spreads current demand while sustaining one word per ready clock. An isolated write can wait one extra beat. Backpressure holds the word stable. Times are in ns relative to the 100 MHz FPGA base phase before routing delays.

| Profile | D0–7 | D8–15 | D16–23 | D24–31 | Clock rise / fall | Return sample |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12.5 MHz bring-up | 40 | 43.5 | 46.5 | 50 | 1 / 44 | 7.5 |
| 25 MHz centered | 23 | 21 | 19.5 | 17 | 1 / 24.5 | 7.5 |

**Follow the startup sequence at both rates.** Wait for power permission and clock lock, then let the bridge run its enable guard, four clocks with reset asserted and four settling clocks after release. Leave the first return beat idle. At 25 MHz a return sampled immediately at reset release can miss setup. For warm reset, complete the final clock pulse, stop low and assert reset one 100 MHz cycle later. Repeat the sequence.

Start with one row at 12.5 MHz. Wait for compute to finish before uploading the next weights. Keep that sequential schedule at 25 MHz. The 25 MHz clock has little pulse-width margin at the 85 °C buffer limits and fails the 125 °C stress screen. These limits describe component timing. Measure actual operating temperatures.

From the repository root run `make pcb-host` to [trace the netlist](host.py) and `make pcb-link` to audit both [timing profiles](../../../verification/boards/signal/). Run [`make host-check`](../../targets/kr260-host/README.md#simulate-the-bridge) to simulate the bridges from source. The additional `make verify-bridge` needs the powered ASIC netlist and process kit. All these checks run offline.

## Bench checks

**Start the KR260 first and shut it down last.** Mate or disconnect boards only with all power removed. Follow the [assembly checks](assembly.md#hand-assembly-and-first-power) before fitting the CoB.

- **Start.** Keep SW1 OFF and the bridge disarmed while configuring the KR260. Connect [USB power](schematic.md#follow-the-power) and clear pending ARM requests before setting SW1 to RUN. Check the rails and power status before enabling the [12.5 MHz link](#link-timing).
- **Stop.** Finish transfers, stop the clock cleanly and cancel ARM in the bridge. Verify isolation at the [buffer enables](#isolation), set SW1 to OFF and unplug USB before shutting down the KR260.
- **After an interruption.** A pending ARM can reconnect when power returns. Keep SW1 OFF until you have cleared the software request and verified isolation. SW1 stops the chip rails only. USB still powers AUX.

On KR260 A02, PL_3V3 powers the FPGA bank. U19 sees J20.11 through [U42](https://www.st.com/resource/en/datasheet/stmps2141.pdf) and local capacitance. Treat J6.11 as a presence signal. A 3.05 V plateau can leave return drive enabled. Short faults can outrun the monitors.

- Use dummy loads without the CoB to check slow ramps, interrupted startup, isolation and power-off leakage. Before driving the FPGA, test falling host voltage on a fixture. Observe J6.8, both enables and J5.2 held high. Record unloaded KR260 shutdown separately, comparing PL_3V3 at U2 with J20.11.
- With the link disarmed, check [rail settings and sequencing](README.md), AUX, VCCO and DC ground offset before fitting the module.
- Scope both sides of U12 and the clock at J1. Keep D16 low during reset release to avoid a repeated crossing. Inspect [data settling and the first valid return](routing.md#signal-margin). Measure rail ripple and U3 temperature under sustained traffic.
