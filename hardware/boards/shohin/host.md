# KR260 host interface

One KR260 drives one Shohin. Use four direct Pmods, a 300 mm 40-way ribbon and the [polling bridge](../../targets/kr260-host/README.md). Keep reset on the ribbon. The carrier supplies the chip and buffers. Share ground with the KR260.

[Schematic sheets 4–9](schematic.md) cover the socket and interface. Run `make pcb-host` from the project root. The [checker](host.py) reconciles the [contact list](host.csv) with the CoB, KR260 and FPGA maps and traces each path through actual resistor and IC pins in the KiCad netlist. The [layout](placement.md) routes all 46 paths. **Use the Shohin FPGA pin mapping.** The straight-through prototype image delivers the wrong write bytes.

## Connections

The four physical write bytes, starting at the least significant byte, carry ASIC bytes **3, 1, 2, 0**. The FPGA swaps the outer bytes and the board restores their order at J1. Keep software, CRC and readback in logical order. The [pin map](host.csv) gives the physical FPGA port under `signal` and the logical ASIC input under `socket_signal`. D00–D31 on the schematic are physical lane names.

Use `make host-check` with a sibling Penzai checkout and Icarus Verilog.
This tests both four-byte bridges. For the [first lab tests](../../targets/kr260-host/README.md),
start at 12.5 MHz with one row. Wait for compute to finish before uploading
the next weights. Keep the default sequential schedule when moving to 25 MHz.
The bridge sets the launch phases. The runtime controls the schedule.

| KR260 → carrier | Pins in use |
| --- | --- |
| J2 → J3, J18 → J4 | ASIC data 24–31 and 8–15 respectively |
| J19 → J5 | Return byte 0–7 |
| J20 → J6 | 2 return VALID, 3 clock, 4 return READY, 5 forward VALID, 6 enable, 7 forward READY, 8 active-low power status, 11 host 3.3 V sense and status pull-up |
| J21 → J7 | ASIC data 16–23 then 0–7, reset on 7 (AG14), quiet guard on 11 (AB14) |

Keep the 47 Ω R80 on D14 fitted. The R80 removal instruction applies only to the historical fixture. Verify J7.11 is isolated from J1.26 with power off. Connect every ground and isolate all host power contacts except J6.11.

- **IRQ** — The bridge drives AB14 low and polls for completion. Never connect this guard to J1.26, the ASIC's active IRQ output.
- **Unused host inputs** — Pull J6.1 (AC12, return clock) and J7.21 (AC13, SPI MISO) low through separate 10 kΩ resistors. Keep reset on J7.7. Moving it to AC12 would add a filtered Pmod path and require a new FPGA implementation.
- **Socket** — Pull J1.12 and .13 low and J1.23 up to VIO, each through 10 kΩ. Leave J1.16, .17, .20, .21, .22, .26 and .27 open.

### Fit

Coordinates use the [board datum](placement.md#mechanical-references). Mount all five at +90° on top.

- J3–J6 use Würth 61301221021 at X = 20, 42.86, 65.72, 88.58 and Y = 0. Pin 1 is the upper contact at the SFP end, with its tail at (X + 6.35, 6.58).
- J7 uses Würth 61204021621 centered at (60, 20), pin 1 at (35.87, 21.27), notch toward J1. Use a straight-through cable with both sockets on the same face. Exit J21 to the right in the top view with the host above Shohin. Verify the stripe and continuity at both ends.
- All five headers pass the placement rules on the board. Nominal A02 solid fit at a 0.5 mm board gap leaves about 13 mm over the fan with the tested 10 mm bend radius. Allow about 70 mm above the host. The 250 mm trial had only 2.55 mm fan clearance. The left fold hit a part beside J21. Before ordering, verify simultaneous seating, grounds 9/10, pin 1 and support height on the real kit. Check fan airflow and the 0.36 mm clearance to the assumed 20 mm SFP accessory.

## Isolation

U12–U18 are [SN74LVC541APWR](https://www.ti.com/lit/ds/symlink/sn74lvc541a.pdf) buffers on 3V3_AUX. Four send data, one sends clock/reset/VALID/READY, one receives the byte and one receives both return controls. Each has 100 nF local bypass. Ground unused inputs and leave unused outputs open.

All 46 buffer inputs and the 36 forward destinations have 10 kΩ pull-downs. The ten FPGA return inputs use **2.2 kΩ** at RN21, RN22, R141 and R142. With the buffers off, the clock rests low, reset stays asserted and the FPGA reads zeros. RN1–RN22 contain four **isolated** resistors each, with pairs 1–8, 2–7, 3–6 and 4–5. Four discrete resistors complete the return controls.

Both active-low enables must be low to connect. Pull each enable net up to AUX. U20 is a [dual Schmitt inverter](https://www.ti.com/lit/ds/symlink/sn74lvc2g14.pdf) that drives both nets.

1. **Power permission.** U19 is a [TPS3808EG01](https://www.ti.com/lit/ds/symlink/tps3808e.pdf) on AUX. Monitor J6.11 through 61.9 kΩ over 10 kΩ (0.1%) with 1 nF from SENSE to ground. Feed PG_ASIC to MR. Tie CT to AUX through 100 kΩ for a 180–420 ms delay, covering the required 25 ms of continuous good power. Pull RESET up to AUX and invert for EN_PWR_N (pin 1 on each buffer). U21 reports this through an [open-drain buffer](https://www.ti.com/lit/ds/symlink/sn74lvc1g07.pdf) to J6.8 with a 10 kΩ pull-up to J6.11. Status must work before the host requests enable.
2. **Host permission.** Pull J6.6 down with 2.2 kΩ and invert for EN_HOST_N (pin 19). The bridge checks clock lock, inserts an enable guard, then gives four reset clocks and four settle clocks. Clear any stale request before switching RUN. For a warm reset finish the last pulse and stop low.

The stable-state logic passed 32 combinations. Verify supervisor delays, slow ramps, output-enable fanout, power-off leakage and interrupted startup on a fixture. Short faults can outrun the monitors. Keep the chip out until this passes.

[U3](https://www.ti.com/lit/ds/symlink/tps7a20.pdf) supplies 300 mA. Budget **164 mA** for AUX at 3.3 V. This combines 127 mA dynamic, all 46 destination pull-downs high and 10 mA overhead. The estimate uses TI’s 33 pF typical per driver, 25/60 pF forward/return loads, a 25 MHz clock and alternating words. A 50% increase in internal capacitance at 3.3495 V raises the estimate to 199 mA.

**Start at room temperature.** At 5.15 V input, 3.2505 V output and 164 mA load plus 2 mA ground allowance, U3 dissipates about 0.32 W. The datasheet DBV thermal reference predicts a 60 °C rise. Measure the assembled board under load before testing warm. The +85 °C timing screen does not establish a safe ambient temperature.

## Damping and routing

All resistors below are 1%. Route over continuous ground. Keep the forwarded clock away from switched power and parallel data runs. Lengths are carrier copper only. Use the actual CoB geometry beyond J1.

| Segment | Treatment | Routed length (mm) |
| --- | --- | ---: |
| J3 and J4 to forward buffers | 22 Ω series by J3.1/.2 and J4.1/.2 on D0/4/8/12. Other lines direct. | 23.91–38.62 |
| J7 to forward buffers | 56 Ω in series with 51 pF ±1% C0G **to ground** at each receiver | Data 14.92–37.93, reset 46.32 |
| J7.11 guard | 2.2 kΩ in parallel with a series 22 Ω and 220 pF branch to ground | Local |
| Forward data buffers to J1 | 47 Ω series beside each driver | 12.34–58.83 |
| J1 to return buffers | 68 Ω series near J1 on all ten | 12.26–40.40 |
| Return buffers to Pmods | 28 Ω at driver for J5.1/.2 and J6.2, 62 Ω for the other seven | 36.92–50.03 |

The KR260 A02 has 20 Ω + 33 pF shunts on contacts 1 and 2 of the Pmods. Four incoming lanes rang inside the receiver model without the 22 Ω parts. Filtered returns showed extra crossings at 56–60 mm. Use the [Murata 51 pF part](https://jlcpcb.com/partdetail/C710654). The −5% trial rebounded through 0.8 V on D17 and −2% repeated the crossing inside the receiver. Both ±1% endpoints passed that pattern.

### Routed paths

Lengths below come from the KiCad track centers. They exclude resistor bodies, via barrels and the separate pull-down branches. The clock takes two layer changes after R114 to keep away from the regulator reference. See the [reference plane checks](placement.md#fit-and-routing-checks) for return paths.

| Path in signal order | To buffer (mm) | From buffer (mm) | Vias before / after |
| --- | ---: | ---: | ---: |
| Clock · J6.3 → U12 → J1.8 | 45.63 | 16.18 | 0 / 2 |
| Q0 · J1.37 → U17 → J5.1 | 18.72 | 48.25 | 0 / 1 |
| Q4 · J1.33 → U17 → J5.2 | 24.75 | 45.25 | 2 / 2 |
| Return VALID · J1.28 → U18 → J6.2 | 36.07 | 44.74 | 2 / 1 |

Keep **28 Ω at R120, R128 and R138**. The three KR260 lines with shunts show early ringing even with damping. In 750 fitted-supply cases, 63 crossed a [guaranteed level](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/PL-I/O-Levels) more than once at the package, 75 at either the package or modeled die. None recrossed the [1.65 V timing reference](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/Input-Delay-Measurement-Methodology). The actual threshold can differ. Use the last entry into guaranteed logic for setup and the first exit for hold.

### Receiver bias

With AUX at 3.3495 V, FPGA VCCO at 3.135 V and carrier ground 20 mV high, a stiff driver through 28 Ω leaves **6.36 mV** to the [steady input ceiling](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/Recommended-Operating-Conditions) of 3.335 V. This includes 1% resistor extremes and [15 µA leakage](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/DC-Characteristics-Over-Recommended-Operating-Conditions). Adding worst-direction resistor drift over a 65 °C change leaves 5.58 mV. A sustained offset above 25.58 mV could use up that allowance. The 10 kΩ option exceeded the ceiling by 25.75 mV at the same 20 mV offset before drift.

All ten FPGA inputs use LVCMOS33 in HD bank 43 with no internal pull selected. At the fitted supply limits, the [AMD transient screen](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/VIN-Maximum-Allowed-AC-Voltage-Overshoot-and-Undershoot) passed. In any 40 ns interval the total time above VCCO + 0.20 V was at most 5.020 ns and below −0.20 V at most 0.625 ns. Peaks reached VCCO + 0.503 V and −0.245 V rounded outward. With the receiver referenced to KR260 ground, IBIS clamp current peaked at 3.284 mA against 10 mA per pin. The sum of ten individual peaks was 12.23 mA rounded up against 200 mA for the bank. Other bank users and supply collapse are outside this comparison.

The separate stress set includes a 3.60 V driver against 3.135 V VCCO. It passed the short-excursion and current tests but **fails steady high**. Keep AUX inside its specified range.

## Link timing

Each profile clocks a complete word per ready beat. The four **physical** bytes
switch at different times to spread the current demand. These are nominal
times in ns relative to the 100 MHz FPGA base phase, before routing delays.

| Profile | D0–7 | D8–15 | D16–23 | D24–31 | Clock rise / fall | Return sample |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12.5 MHz bring-up | 40 | 43.5 | 46.5 | 50 | 1 / 44 | 7.5 |
| 25 MHz centered | 23 | 21 | 19.5 | 17 | 1 / 24.5 | 7.5 |

The centered bridge reserves a word before launching any byte. A new isolated
write can wait one extra beat. Backpressure holds the entire word stable.
Keep four clocks in reset and four settling clocks after release. Leave
the first idle beat before consuming returns. Warm reset must follow a
complete final pulse.

The [lab supply windows](README.md#where-the-power-goes), both routed FPGA
corners, nine ASIC corners and 92 board legs enter the timing check. These
margins in ns include expanded receiver thresholds, independent line and
driver corners, selected ±20 mV ground offsets and repeated clock pulses.
They use the [85 °C buffer limits](https://www.ti.com/lit/ds/symlink/sn74lvc541a.pdf#page=8).

| Profile | Write setup / hold | Return setup / hold | Clock high / low | FPGA setup / hold |
| --- | ---: | ---: | ---: | ---: |
| 12.5 MHz bring-up | 10.038 / 26.796 | 42.043 / 5.704 | 20.073 / 20.871 | 1.592 / 0.035 |
| 25 MHz centered | 2.007 / 2.866 | 1.869 / 5.764 | 0.471 / 0.419 | 1.293 / 0.015 |

**Keep the reset sequence.** At 25 MHz, return bits 0, 4, 5 and 6 can
miss an immediate sample during reset release by up to 3.686 ns. The
settling sequence leaves 36.315 ns for those paths. All active transfers
retain single-cycle timing. With the 125 °C buffer limits, the clock misses
by 0.529 ns high and 0.581 ns low, and return VALID fails at reset. Use
the 25 MHz profile only for lab evaluation.

The [carrier review](routing.md) covers ringing. Both firmware bundles
passed offline checks. Run `make verify-bridge` to test the powered ASIC
netlist at both rates. This does not load an image on the KR260.

## Bench checks

- Keep the board disarmed. Verify [rail settings and sequencing](README.md#where-the-power-goes),
  AUX, VCCO and DC ground offset before inserting a module.
- Check clock duty near J1, D1/D2 settling, ribbon reset and simultaneous switching. The
  guard study found a repeated crossing in an artificial simultaneous reset
  rise and D16 fall. The bridge holds D16 low during reset release.
- Check J5.1, J5.2 and J6.2 through the first valid return. Measure rail
  ripple and U3 temperature under sustained activity.
