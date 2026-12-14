# Does a quiet input bus improve the supply margin?

This test isolates the electrical effect of host data switching. It holds
all 32 H2C drivers at their initial low state for the five cycles starting
at cycle 534. It keeps the clock running, READY switching and the original
on-die current waveforms, including four bank 1 writes and one bank 2
read. It cannot deliver that payload. A real stall can also change when
the ASIC accepts and processes words.

## Result

Silencing the input bus gives no useful core margin in this stress test.
The I/O ring is much quieter. The [per-run results](quiet-bus.csv)
combine into the following ranges across the two core source endpoints.

| Host data | Lowest core | Highest core | I/O ring |
|---|---:|---:|---:|
| Three aligned 32-bit transitions | 3.00461 V | 3.59553 V | 3.13734–3.50047 V |
| Held low | 3.00446 V | 3.59628 V | 3.27122–3.35896 V |

The limiting write occurs in cycle 536. The original host already holds
its word over this cycle under backpressure. The lowest core voltage
occurs at 113.85 ns in both cases. The first write, before any data
transition in this window, already reaches 3.00541 V at the low source.
A scheduling change would need to alter die activity or its overlap
to gain substantial margin here.

All 17 solver inputs for each held-low run matched a fresh reconstruction
from the routed powered capture byte for byte. The simulations covered
40,289 local voltage probes for 200 ns. The independent 1.25 ps replay
reproduced the core extrema within 0.344 mV. The 0.153 mV change in the
minimum is smaller than that discrepancy. These are numerical checks
of this model. They do not establish board or silicon tolerances.

## Reproduce

Use the [guard power setup](../pipeline/power.md) through the guard
capture and split phases. Keep the same `POWER_OUT`, `POWER_BUILD`,
`POWER_LAYOUT` and `PYTHONPATH`. With `trim-min` and `trim-max` as the
aligned controls, run the following from the repository root.

```bash
for endpoint in trim-min trim-max; do
    python3 verification/benchmarks/systolic/schedule/quiet_bus.py "$endpoint"
done
```

The new runs use `$POWER_OUT/calibration/runs/quiet-trim-{min,max}`.
Append `--report` to repeat the checks on completed runs. The wrapper
freezes the two buffer drive controls per data input without deleting
any waveform sample times, channel loads or package wires. It reuses
the existing DC bias, input level, clock, READY, grid current and
independent split-rail replay checks. Both cases use the short bypass
fixture, copper bonds, early SRAM index 2 and 3.3165 V I/O. The endpoints
vary the core source alone around 3.446 V ±0.5%.
