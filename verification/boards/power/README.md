# Shohin power sequencing

Run `make pcb-power-replay` from the repository root with Python, NumPy and ngspice.
The [board checks](../../../hardware/boards/shohin/power.py) cover DC and 84 initial ramps.
These additional simulations write CSVs in `build/boards/shohin/power/`.
Check the CSVs for the startup retries and shutdown imbalance below. Completing the sweep does not guarantee a safe power sequence.

**Start with dummy loads and leave the chip module out.** Capture RUN, PERMIT, VCORE and VIO together.
If the rails cycle, switch off. Check the relative regulator delays before changing C19.
Then check both load directions, PG_ASIC, buffer enable, Q2 gate drive and unplug behavior.
Follow the [schematic guide](../../../hardware/boards/shohin/schematic.md).

| Screen | What the result means |
| --- | --- |
| [Startup skew](startup.py) | 688 cases plus 24 finer repeats. Positive guard means the tracking comparator stayed clear. With 10 and 35 µs turn-on delays the nominal guard is +22.65 mV. Stacked tolerances give −10.94 mV for a 12.55 µs excursion. |
| [Shutdown](shutdown.py) | 259 cases plus four finer repeats. A 12 ms drain pulse with unequal loads, diode drops and assumed regulator recovery gives up to 204.15 mV separation on refinement. A safe differential for the chip is still unknown. |
| [Feedback](feedback.py) | 28 scenarios at two adaptive step limits. The stacked case makes five attempts in 690 ms and never gets host permission. A 33 nF C19 trial starts at 10/35 µs and cycles at 15/40 µs. Both 100 µs fault directions still trip. Keep the fitted 10 nF parts pending measurement. |

## What closes the loop

U11 and the high limits of U9/U10 remove PERMIT. U2 then drops RUN, disables
the regulators, discharges the ramp and switches on Q2. A cleared fault lets U2
retry after approximately 126 ms. A common undervoltage can keep RUN high while
U9/U10 withhold PG_ASIC. D4 pulls PG_ASIC low when RUN falls.

The model holds IF_EN high and uses the earliest U19 release. A 42 Ω dummy load on each rail switches with STABLE. A disturbance
at 350 ms removes either regulator for 1 ms or permanently, offsets the shared
reference, switches off for 15 ms or collapses USB power. After loss of the core
or I/O regulator, modeled permission falls after 65.6 or 38.3 µs respectively.
This includes time for the output capacitors to discharge. Permanent loss produces
retries while the host stays isolated.

**STABLE is only the power permission.** Run `make host-check` separately.
The [KR260 bridge](../../../hardware/targets/kr260-host/README.md) revokes an active
request on power loss. An ARM written while power is already absent can wait for
its return. Clear pending ARM before changing SW1.

## Losing USB or host power

**USB unplug.** The traces impose linear 5.015 V VBUS and 5 V V5 falls over
200 µs and 500 µs respectively. [U1](https://www.ti.com/lit/ds/symlink/tps25940.pdf#page=7)
has a falling PGOOD threshold near 4.20 V and a 420–660 µs delay. The earlier
signals come from other paths. Times below end at STABLE falling.

| Path credited | Modeled response |
| --- | --- |
| Reverse FLT, assuming 10 mV overdrive past the typical −9.3 mV threshold and 1 µs delay | 4.3 µs |
| UV FLT with reverse indication ignored, nominal 4.12 V and 2.2 µs delay | 38.8 µs |
| U2 raw SENSE alone, both U1 outputs ignored | 49.6 µs nominal, about 83 µs in the late case |

HOLD stays near 4.37 V at 12 ms. The model gives U1 no credit below its 2.7 V
input minimum. The 20 µs VBUS control relies on HOLD-powered U2 with VBUS
already gone. V5 is still present at isolation in all these imposed cases.
Scope both falls, PERMIT and STABLE on the actual carrier.

**KR260 brownout with AUX live.** If J6.11 follows FPGA VCCO, R54/R55 and
C50 give U19 an 8.61 µs time constant and a 2.912 V local falling threshold.
With carrier ground 20 mV high this is 2.932 V at the host, about 2.859–3.005 V
including the threshold, divider and leakage allowances. A held 3.05 V
sag leaves STABLE high. The [stiff-driver return screen](../workload/returns.py)
runs out of margin at 3.129 V, just below the [3.135 V operating floor](https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus/Recommended-Operating-Conditions).

A 3.30 → 2.50 V fall over 100 µs or 1 ms leaves about 63–112 µs or 285–575 µs
respectively beyond that screen before STABLE drops. These are sensitivities
for a high return and continued IF_EN. Actual clamp current, FPGA pin state
and tracking of the two supplies during shutdown remain unknown. Follow the [shutdown sequence](../../../hardware/boards/shohin/host.md#bench-checks).
Verify isolation and remove USB power before shutting down the KR260.
Compare J6.11 and VCCO on the bench. On revision A02 of the KR260,
the two nodes share a regulator, but J6.11 sits downstream of a power switch.

## Limits

- The [LT3045](https://www.analog.com/media/en/technical-documentation/data-sheets/LT3045.pdf) approximation uses a current limit and 50 mΩ tracking error.
  The early ramp sweeps SET current timing, output and SET capacitance, input bias,
  load imbalance and differential filter errors. The shutdown sweep varies the
  BAT54C curve, ramp decay, SET clamps and 0/4/15 mA recovery sink.
- RC thresholds approximate [U11](https://www.ti.com/lit/ds/symlink/tlv9022.pdf)
  response at 0.5 and 2 µs. [U9/U10](https://www.ti.com/lit/ds/symlink/tps3700.pdf)
  use the filtered divider, typical hysteresis and 18/29 µs delays. The
  [supervisors](https://www.ti.com/lit/ds/symlink/tps3808e.pdf) use a 0.5 µs
  manual-reset delay and 180 ms U19 release. Nominal SENSE uses 30 µs.
  The late cases start a 50 µs delay at 5% overdrive, with −2% threshold,
  0.1% dividers plus 25 ppm/K over 65 K, 25 nA source leakage and 1.2 nF C50.
  This is a sensitivity trial. Small overdrive can take longer.
  Feedback runs compare 50 and 10 µs maximum steps. The solver refines around edges.
- HOLD assumes 5 µF effective, a 0.4 V diode drop and 50 µA plus the gate network.
  Validate those assumptions, AUX, regulator stability, cable behavior and actual
  isolation latency with instruments. These trials omit hard shorts, inrush,
  silicon current waveforms and operation below device supply limits.
