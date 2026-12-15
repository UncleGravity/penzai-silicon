# Single-supply board fixture

**Do not connect Shohin to this fixture.** The J1 / 3V3 prototype ties core and I/O supplies together. For chip bring-up follow the [CoB requirements](../../releases/gf180mcu/README.md#requirements-for-the-new-motherboard) and the [diagnostic](../../verification/silicon/README.md).

These reference checks describe the polling bridge and single-supply prototype. Start at room temperature.
Only claim the range actually tested. The proposed ambient range is 15–35 °C.
Record board revision, cable, power source, image and source hashes, instrument
uncertainty, temperature and waveforms. Never apply 5 V to J1.

## Before power

1. Disconnect power and the KR260. Set SW2 to DISARM. Confirm R80 is
   absent, U2.16 is isolated from J21.11 and J21.11 measures about 2.2 kΩ to
   ground. The polling FPGA actively drives pin 11 low. A fitted R80 can put
   two outputs in contention.
2. Verify R67 is 47 Ω, R127–R129 are 33 Ω and C9–C11 are 33 pF. Inspect
   polarity, pin 1 and mating depth. Use direct Pmods and the specified 300 mm
   ribbon. A cable substitution needs fresh checks.
3. Verify R200 / R201 are 30.0 kΩ / 6.49 kΩ and R210 / R211 are 4.22 kΩ /
   2.20 kΩ. Confirm the [precision grades](shared/references/parts/socket-divider-3v37.json),
   including tolerance and temperature coefficient. Keep both modules out
   for the following supply and fault tests.

## Power checks for the fixed 3.3 V carrier

Use a dedicated, current-limited 5 V / 3 A USB-C source. There is no PD
negotiation. Check 4.90–5.15 V at J3 across 0–1.25 A and at least 4.70 V at
U11.1 relative to U11.8. U9 power-good enables U11. Expect nominal 3.3735 V before U12.
Keep DISARM selected when changing SW1. Start with an empty socket. Use TP100
for DC checks and short local returns or differential probes for transients.

| Measurement | Accessible point on the revised motherboard |
|---|---|
| Protected 5 V after U9 | TP104, marked 5V |
| Buck output before the socket breaker | Backside C201 or C202, pad 1 |
| Socket supply after the breaker | Topside R115 pad 1, then the mated dummy module |
| Socket power-good | R123 pad 1 |
| Other indicators | TP101 measures U9 power-good. TP105 measures the separate interface 3.3 V rail. |

Power down to fit the dummy module. Reproduce the three core feeds (J1.9,
.46 and .62), the five I/O supplies (.11, .19, .24, .44 and .54) and all six
returns (.10, .18, .25, .45, .53 and .61). Use a representative current split and separate I/O
load. Measure current sharing and the mated voltages against module ground.
Capture startup, repeated 70–100 mA core steps, release, shutdown and reverse
power with each source off in turn. Use a protected fixture for current limit,
latch-off and overvoltage tests. Stop for backfeed or unexpected heating.
Include measurement uncertainty. Keep the normal peak at the R210/R211 divider input below 3.442 V.
Measure R210.1 relative to R211.2 and include instrument error and about
2.92 × [V(R211.2) − V(U12.8)] for ground offset. This is the full divider
voltage, not the OVLO midpoint. Require the mated peak
including faults to stay at or below 3.600 V.

Measure the switch drop with a rated differential probe or subtract two
ground-referenced channels. Never clip a grounded scope return to either
side of U12's positive supply path.

Use the [supply review](../../verification/electrical/power/README.md) to plan the test. Confirm the bond material, wire length and actual source transient before deriving an acceptance limit. Measure both quantities simultaneously.

- F = V(R200.1) − V(R201.2) across the feedback divider
- D = V(U12.5) − V(U12.6) across the switch

Compare the minimum of F − D, less measurement uncertainty, with the recalculated
limit. Include ripple and sag once. Check the
complete path through copper, contacts, package and die when estimating the
**3.000 V local core** floor. A single socket pin cannot establish this.
Power-good can stay asserted below 3 V. Stop on undervoltage even if the LED stays on.

## Full-rate link fixture

Use the matching guarded Penzai f100 build and the
[polling pin configuration](../targets/kr260-host/README.md). Leave archived
1 MHz, VIO, COPY and IRQ-input builds off this board. The full-rate fixture uses a
25 MHz forwarded clock, 23 ns high / 17 ns low and +7.5 ns return sampling.
The Penzai bridge adjusts phase automatically. Do not apply a second +56 step.

Before ARM, set `BOARD` to the SSH destination for the KR260, such as
`user@hostname`. Configure a jump host in SSH if needed. Inspect the running
Linux clock state with this read-only command.

```sh
ssh -o ConnectTimeout=10 "${BOARD:?Set the KR260 SSH destination}" \
  'sudo -n cat /sys/kernel/debug/clk/clk_summary'
```

Require `pl0_ref` near 100,000,000 Hz and a nonzero enable count. Missing access
or an unavailable clock entry leaves the prerequisite unverified. Check PS
reset release. STATUS cannot report phase lock. Verify the resulting clock
and capture phase separately with probes or a debug build. Keep DISARM selected while loading images.
Before **every** physical ARM, including crash recovery, confirm bridge
identity and enable capability, write CTRL=1 to disable and reset, then
require STATUS low byte 0x80. The FPGA cannot sense SW2. Never move to ARM
with an enable request pending, even if no clocks are visible. Check isolation and reset sequencing at J1 with the fixture
first. An early request may wait at 0xE0. On enable expect an eight-cycle
guard, about 111 ns to the first rising edge in digital simulation, four
reset clocks and four settle clocks. Verify the actual buffer and socket
edges. Test power loss during startup and warm reset on the fixture. Once
enabled, a synchronized PG failure or latched clock fault must revoke
permission until a fresh request. Very short PG pulses can be missed.
Physically disarm before restoring a failed supply.

## Loss of socket power

DISARM before changing power. Verify the enable request is clear and the socket is de-energized before fitting or removing a module. The yellow indicator shows switch position only. If the socket loses power during ARM, disarm immediately and repeat the fixture checks before fitting silicon.

SW2.6 supplies R122 from the interface rail. In ARM this 10 kΩ bias can still drive J1.23 when buffers are off. With the socket forced to 0 V and the interface at 3.3 V, an isolated typical pad simulation gave 0.635 V and about 267 µA into the dead rail. This is a forced-fault calculation. Voltage on a floating module and the allowed injection current remain unknown. Active forward channels can also source current before power-good drops. Neither the eFuse nor the digital enable guard guarantees the local 3.0 V floor.

Test socket loss on the empty fixture with current limiting, before using a live module. Record J1.23, both supplies, PG and buffer enable. Do not use this board for hot swapping or assume it tolerates arbitrary supply sequencing.

## Bench sequence and pass criteria

1. Power down fully and fit the CoB only after the fixture checks pass.
   Repeat the disarmed checks, select ARM and call `AsicClient::reset()` then
   `info()`. Require a valid Rev 3 identity, CRC and capacity. Local active
   alone cannot establish a chip response. Verify distinct patterns at both
   ends of each bank in reverse read order, then a known-answer matrix job
   against the software reference. Check the full 16 KiB and retention with
   a recorded dwell. Save diagnostics at the first failure.
2. Check clock, reset, READY and both directions of data at the receivers.
   Include simultaneous D17–D19 rises, opposite D18/D19 transitions, the 70% reset
   crossing and rail excursions. Confirm positive setup and hold on both
   edges with instrument uncertainty. Check TP105 and the local I/O rail
   separately. Confirm that reset excursions at the pad stay within 300 mV
   of either rail and investigate any threshold recross. The 3.280 V I/O
   low-rail test in simulation cannot be inferred from the core calculation.
   Alternate 0x00 and 0xFF on the return byte. Capture U1 inputs, the I/O
   supplies and nearby grounds. Watch for negative excursions and false
   transitions on quiet controls. A socket probe cannot directly establish
   the on-die I/O supply peak.
3. Repeat 20 coordinated restarts, one hour at full traffic and ten minutes
   with stalls. Require progress, correct data and zero protocol, CRC or
   timeout errors with no hidden retries. Repeat at the claimed endpoints.
4. Stop transfers and close transport before DISARM. After power loss check
   the rails, issue a fresh reset and repeat INFO and the known answer. A
   latched clock fault needs processor-side bridge reset and phase adjustment.
   After a crash check DISARM manually. Remove all power before handling.

## ECP5 module

Qualify this separately. Ramp a **dummy** from low load towards 1.104 A.
Stop before any contact exceeds 0.300 A including measurement error. A
mismatched contact model exceeded that limit. Verify 3.135–3.465 V at
the module during normal operation and guard against USB programmer backfeed. Require a
matching polling-compatible host, FP32 module image and external timing
review before exercising it. The archived exerciser used different timing.
