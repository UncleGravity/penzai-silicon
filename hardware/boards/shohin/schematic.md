# Shohin carrier schematic

[KiCad 10 project](shohin.kicad_pro) · [Parts list](bom.csv) · [Routed copper](routing.md) · [Socket map](README.md)

Run `make pcb-host` from the root for ERC, the [power and BOM check](verify.py), the [host wiring check](host.py) and a nine-page PDF in `build/boards/shohin/`. Run `make pcb-check` to include the layout and saved results. Keep the chip off the board for the first power tests.

## Follow the power

![USB-C feeds three regulators through U1. SW1 disables the two chip rails together. Auxiliary power and the reference remain live.](diagrams/power-tree.svg)

Gold traces the supply paths. Teal shows the shared setpoint and the shutdown control. The voltages are targets with both rails running. **Unplug USB to remove auxiliary power.**

1. [Entry](shohin.kicad_sch) — Use a dedicated regulated USB-C 5 V supply rated for at least 1 A. Target 4.85–5.15 V **at J2** under load. Two independent 5.1 kΩ pulldowns request 5 V. There is no PD, data or current negotiation. The [TPS25940A](https://www.ti.com/lit/ds/symlink/tps25940.pdf) limits inrush and reverse current. Nominal input cutoffs are 4.44 and 5.37 V, with a roughly 0.6 A limit. Verify plug-in overshoot at TP1 against the 5.5 V downstream operating ceiling. The TVS alone cannot enforce this.
2. [Regulators](rails.kicad_sch) — One [ADR4533B](https://www.analog.com/en/products/adr4533.html) and [OPA388](https://www.ti.com/lit/ds/symlink/opa388.pdf) ramp both [LT3045s](https://www.analog.com/media/en/technical-documentation/data-sheets/LT3045.pdf) together. The shared setpoint is 3.300 × (1 + 110/8250) = 3.344 V. Separate 100 µA SET currents through R23 (562 Ω) and R26 (301 Ω) add 56.2 and 30.1 mV. Each regulator has a nominal 200 mA limit. Measure R22 and R25 directly for a rough 1.5 mV/mA current monitor. Keep their ground returns local.
3. [Protection](protection.kicad_sch) — SW1 stops both chip rails. The auxiliary supply and reference stay live with USB attached. The [TPS3808E](https://www.ti.com/lit/ds/symlink/tps3808e.pdf) senses raw VBUS and waits about 126 ms after PERMIT recovers. Two [TPS3700s](https://www.ti.com/lit/ds/symlink/tps3700.pdf) monitor each regulator. Below the nominal 3.29 V window the green LED stays off and the host must remain isolated. Above 3.54 V either monitor removes permission. A [TLV9022](https://www.ti.com/lit/ds/symlink/tlv9022.pdf) also removes permission if the filtered outputs separate by more than V5/47, about 106 mV. This catches a missing rail on startup. Both rails stalling together below the window blocks host operation but leaves the regulators enabled.
4. [Socket](socket.kicad_sch) — One 470 nF carrier capacitor per positive contact, in addition to the assumed eight 1 µF parts on the CoB. Use the die bond map. Of the 56 signal contacts, 36 receive signals from the KR260, ten send signals back, three set the SPI idle state and seven stay open.

A stop discharges C17 and turns Q2 on through the second half of the [TMUX1136](https://www.ti.com/lit/ds/symlink/tmux1136.pdf). D6 steers more current from the higher rail into R39. D3 and C9 keep the supervisor and switch powered during unplug. **A cleared fault permits automatic retry.** Move SW1 to OFF before diagnosing any repeated starts.

## Follow the signals

5. [KR260 connectors](connectors.kicad_sch) — Four Pmods carry logical bytes 3 and 1, readback and control. J7 carries bytes 2 and 0 plus reset. D00–D31 label physical lanes. See the [pin map](host.csv).
6. [Interface enable](enable.kicad_sch) — The seven buffers need both valid supplies and a host request. The host can read power status while isolated.
7. [Forward 0–15](forward-low.kicad_sch) — The two Pmod bytes use extra series resistance on the four lanes with filters on the KR260.
8. [Forward 16–31](forward-high.kicad_sch) — The two ribbon bytes use a series RC branch to ground at each receiver.
9. [Clock and readback](link.kicad_sch) — R143 (5.1 Ω) feeds the clock from J6.3 to U12.2. Reset, handshakes and the return byte share this sheet. Follow the [damping and length targets](host.md) for this board.

## What to check before fitting the chip

| Check | Design evidence | Acceptance on the board |
| --- | --- | --- |
| DC accuracy | Component errors reach ±6.026 mV on core and ±5.447 mV on I/O. | Check the [probe-pair limits](assembly.md#hand-assembly-and-first-power) with a calibrated meter over input, load and temperature. Allow for ground offset, leakage and aging. |
| Startup | All 36 normal cases reached 3.34072 V on both rails by 14.559 ms. Minimum comparator margin was 18.78 mV. All 48 delayed or missing rail cases crossed the fault threshold by 81.92 µs. | Scope RUN, both outputs and PG_ASIC. Check for false retries, shutdown on fault and host isolation. Allow 25 ms after continuous power good. |
| Stop and unplug | With 12 ms active discharge, modeled peak separation was 26.74 mV nominal and 184.48 mV with unequal capacitance, 20 mV diode mismatch and 15 mA residual load on one side. | Test both orders of imbalance, hot unplug and restart. Scope Q2 gate for at least 12 ms of drive. |
| Power integrity | [Copper extraction](routing.md) covers both regulator feeds. | Verify both outputs under dynamic load. Use the coupled die and bridge checks to assess the chip. |

The [DC calculation](power.py) includes reference accuracy, drift, assembly, line and buffer errors. It uses 0.1% resistors at 25 ppm/°C (10 ppm/°C for R21) over a 45 °C excursion, ±2% SET current and ±2 mV regulator offset. That leaves 0.775 mV on core and 2.988 mV on I/O. At 385 mA input, estimated probe-pair drops of 0.124 and 0.077 mV reduce the remaining allowances to **0.65 mV and 2.91 mV**. Include meter uncertainty when checking the limits.

**Keep R26 rated above 100 mW.** At 5.5 V across R26, a SET fault could draw 18.31 mA and dissipate 100.71 mW. Compare with the [20 mA absolute maximum](https://www.analog.com/media/en/technical-documentation/data-sheets/LT3045.pdf#page=3) and the [Vishay TNPW0603 general rating of 110 mW at 70 °C](https://wwwlegacy.vishay.com/docs/28758/tnpw_e3.pdf#page=2). Verify plug-in overshoot, derating and fault duration. Sustained shorts are outside the model.

Run `make pcb-power-replay` to sweep the four combinations of independent DC endpoints, three capacitor and input profiles, and seven enable sequences. Normal starts include 0 or 25 µs skew. The faults delay one rail by 100 µs or hold it off. The open-loop ngspice model starts at RUN with a settled reference, idealized 160 mA regulators and no silicon load. It checks first threshold crossings. The [feedback and shutdown sweeps](../../../verification/boards/power/README.md) add the control response. Confirm actual delays, loop stability and output separation on hardware.

### First power-up without the CoB

- **Start with dummy loads.** Capture RUN (TP3), PERMIT, PG_ASIC (TP12), TP8–TP9 and TP10–TP11. Both rail pairs have ground on the right.
  The standard sweep assumes one regulator responds immediately. With
  hypothetical 10 and 35 µs delays and stacked tolerances, the tracking
  comparator crossed its trip point by 10.94 mV for a 12.55 µs excursion.
  The [feedback check](../../../verification/boards/power/README.md) predicts repeated restarts there. A 33 nF C19 trial still cycles for a 15/40 µs pair. Keep 10 nF pending actual delay measurements. Test both fault directions before fitting silicon.
- **Step the loads independently.** Check oscillation, settling and rail
  interaction. Probe raw VBUS at J2 and protected V5 at TP1. Measure U3 temperature under load.
  The capacitor model estimates 25.85 µF effective per rail. Mounted
  impedance and loop stability still need measurement.
- **Stop, unplug and restart.** Additional discharge scenarios reached
  204 mV separation with unequal loads and an assumed recovery current.
  Verify the actual waveforms and Q2 drive with each rail loaded in turn.

## Place the supply loops first

Sense OUTS at C20 and C26 with separate short traces. Keep each regulator’s four 10 µF output loops independent, with at least 10 µF effective, ESR below 20 mΩ and ESL below 2 nH. Keep the feedback and reference returns clear of load current. Place each 0402 bypass beside J1 with a nearby ground via.

## Parts

The [BOM](bom.csv) covers 281 parts per carrier. The [assembly checklist](assembly.md) covers 276 factory placements across 71 codes. For hand-fit U11, use the matching alternate stencil, BOM and placements. Install and inspect U11 before power. Check the [2.2 kΩ arrays](https://www.lcsc.com/product-detail/C414595.html) against the quoted minimum and feeder allowance. Hand-fit four [Würth 61301221021](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61301221021/4846845) and one [Würth 61204021621](https://www.digikey.com/en/products/detail/w%C3%BCrth-elektronik/61204021621/4846944) per board. The 14 bare test pads need no parts. Stock is unreserved. Recheck availability, the [socket](https://jlcpcb.com/partdetail/C19089262), assembly minimums, the USB shell process and orientation at quoting.
