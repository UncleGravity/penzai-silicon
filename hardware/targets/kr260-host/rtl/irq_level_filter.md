# Standalone IRQ filter

The [KR260 bridge](../README.md#polling-and-reset) polls for responses and leaves this circuit disconnected. The carrier isolates IRQ from the ribbon and the FPGA drives AB14 low. These tests cover the [filter](irq_level_filter.sv) in isolation.

Two synchronizer registers feed a consecutive-sample counter. Both transitions require `STABLE_SAMPLES` matching samples. The default of three adds 40–50 ns from an input transition to notification at 100 MHz. Active-low synchronous reset clears the synchronizer, counter and output and requires a running clock.

IRQ indicates a pending response. A five-byte status and CRC frame takes at least 200 ns at 25 MHz. Stalls extend it and reset can truncate it. A filtered level can persist after the response or merge short gaps. Always use READY and VALID for beat acceptance.

## Focused tests

Run from the repository root in `nix develop .#core`.

```sh
python3 -B -m unittest discover -s verification/unit -p test_irq_level_filter.py -v
verilator --lint-only --Wall --top-module irq_level_filter \
  hardware/targets/kr260-host/rtl/irq_level_filter.sv
```

Set `IRQ_TEST_OUTPUT` to a fresh directory to keep the logs. The [testbench](../../../../verification/unit/test_irq_level_filter.py) uses Icarus (`IVERILOG` and `VVP` overrides). Missing Icarus skips the simulation.

The test rejects depth 1 and exercises depths 2, 3 and 5 at 105 phases per 10 ns period. Per depth it checks 1,260 cases of short pulses in both polarities (2.64, 5 and 8 ns, individually and in 16-pulse trains 40 ns apart), partial counts, 200 ns responses, latency and reset.

## Limits

The synchronizer uses AMD’s [ASYNC_REG](https://docs.amd.com/r/en-US/ug912-vivado-properties/ASYNC_REG) and [SHREG_EXTRACT=NO](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SHREG_EXTRACT). Physical integration would require clock-domain crossing, placement, reset and timing checks. Digital tests exclude metastability, input thresholds and pulse stretching. Longer or repeated interference can produce a qualified level.

In the fixture protocol, IRQ stays low throughout accepted headers and WRITE/RUN payloads. If ACCEPT clears IRQ on edge E0, the registered ready path delays the next payload acceptance until at least E2 (80 ns at 25 MHz). After a terminal response the next header waits until at least E3 (120 ns). These bounds apply to the tested controller and traffic. Physical coupling analysis would also need pad delay, propagation and ringing.
