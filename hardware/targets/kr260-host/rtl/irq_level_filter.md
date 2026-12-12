# Optional host IRQ filter

`irq_level_filter.sv` is a standalone experiment for an interrupt-driven host.
The [polling board](../README.md) isolates IRQ from the ribbon. The current
KR260 images drive AB14 low, leave the filter unused and reserve the old VIO
IRQ bit as zero. The following filter results concern the earlier input path.

Two synchronizer registers feed a consecutive-sample level qualifier. The
default `STABLE_SAMPLES=3` changes either output level only after three successive
synchronized samples disagree with the current level. A matching sample clears
the pending count. `rst_n` is an active-low **synchronous host-domain reset**;
reset clears the output, synchronizer and partial count. It needs a running
clock. Future integration must supply an appropriate reset/disarm signal.

The synchronizer uses AMD's [ASYNC_REG attribute](https://docs.amd.com/r/en-US/ug912-vivado-properties/ASYNC_REG)
and [SHREG_EXTRACT=NO](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SHREG_EXTRACT).
These identify the intended register chain; they do not establish its physical
metastability performance. An eventual Vivado implementation must inspect CDC,
placement, reset release and timing. No physical synchronizer qualification was
performed here.

The actual host clock is 100 MHz (`hardware/targets/kr260-host/kr260.tcl`). Default digital
qualification latency is 40–50 ns for a sustained input transition. The current
memory controller's shortest normal IRQ phase is a five-byte status/CRC frame:
at one accepted byte per 25 MHz cycle, IRQ stays HIGH for at least 200 ns.
Stalls lengthen it. READ/INFO keep IRQ HIGH across their full response. Reset can
truncate a response and is handled separately.

IRQ is a pending-response **level**, not an event counter or a replacement for
the stream handshake. A qualified level can remain HIGH briefly after the
response finishes, and short gaps may be merged. Its notification latency must
not gate or alter beat acceptance. The default rejects the studied short digital
pulses; longer or coherently repeated interference can qualify as a level.

## Focused tests

Run from the repository root with Icarus Verilog on PATH, or set `IVERILOG` and
optionally `VVP` to explicit executables. Use a fresh output directory:

```sh
IRQ_TEST_OUTPUT=build/verification/irq \
  python3 -B -m unittest discover -s verification/unit -p test_irq_level_filter.py -v
verilator --lint-only --Wall --top-module irq_level_filter \
  hardware/targets/kr260-host/rtl/irq_level_filter.sv
```

Without `IRQ_TEST_OUTPUT`, the test uses a temporary directory. Without Icarus,
unittest reports this optional RTL suite as skipped, never as a simulation pass.

The archived study `ribbon-timing-20261030/irq/run-2` reported:

- Depths 2, 3 and 5 run the actual compiled RTL; depth 1 is rejected.
- Each depth checks 105 phases across the 10 ns host period, bracketing selected
  sampling edges by 1 ps without relying on exact-edge simulator race ordering.
- Both polarities of 2.64, 5 and 8 ns pulses are checked individually and in
  16-pulse trains at 40 ns spacing: 1,260 scenarios per depth.
- Two additional cases check that fewer than the required consecutive samples
  do not accumulate across a matching level.
- Each phase also checks a genuine 200 ns response, both level transitions and
  notification latency. Reset checks cover partial qualification and an active
  output.

These are deterministic digital input tests. They do not simulate metastability,
the analog FPGA threshold, pulse stretching in a real input register, arbitrary
noise patterns, or the ribbon's effect on forward data. The first run is kept;
run 2 adds an explicit constant-width cast and time units after lint feedback.

## IRQ as an aggressor

In the current compliant test-engine/controller protocol, IRQ is LOW throughout
accepted forward headers and WRITE/RUN payloads. The engine waits for the fifth
protected status byte before entering payload or the next command. IRQ changes
at response boundaries; it is not an independent free-running aggressor.

The registered ingress frontend provides a cycle-level separation: after
WRITE/RUN ACCEPT clears IRQ at module edge E0, its first subsequent physical
payload acceptance is no earlier than E2 (80 ns at 25 MHz). A terminal response
then enters HEADER_START, making the next header acceptance no earlier than E3
(120 ns). This follows the controller's registered ready and the frontend's
additional registered ready. IRQ assertion follows completed input reception
while the engine waits for the response.

This is an RTL phase relationship, not an analog settling guarantee. Pad/buffer
delay, propagation and ringing must be included before excluding IRQ coupling
from a physical sampling window. Other host traffic patterns cannot inherit
this exclusion without checking their protocol behavior.
