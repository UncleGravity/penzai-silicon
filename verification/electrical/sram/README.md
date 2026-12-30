# SRAM electrical checks

Run the fast bitline sweep for power-model changes. Run the complete macro separately when validating the library or a candidate for release. Both use the pinned GF180MCU 1024 × 8 SRAM schematic and ngspice 47. Waveform replay requires NumPy.

The constant-voltage test (`check.py --volts`) needs only the pinned PDK and ngspice. For the sequence below, set `POWER_BUILD` and `POWER_LAYOUT` to a [routed build and its candidate directory](../../../hardware/targets/gf180-asic/README.md#choose-a-layout) with models and maximum-capacitance SPEF. The waveform tests also need a private five-cycle capture from the corresponding [power study](../power/README.md#replay). Set `RAIL` to that 25 MHz `extrema.npz` and derive `SKEW_NS` and `OFFSET_NS` from the capture.

```sh
out=build/verification/sram
src=verification/electrical/sram
asic="${POWER_BUILD:?Select the routed build}"
rail="${RAIL:?Select the rail capture}"
python3 "$src/loads.py" --out "$out/loads" --models "$asic/models" \
  --spef "${POWER_LAYOUT:?Select the route}/signoff/spef/max.spef" --load-pf 0.4
python3 "$src/sweep.py" --out "$out/bitline" --rail "$rail" \
  --skew-ns "${SKEW_NS:?Set the clock skew}" --offset-ns "${OFFSET_NS:?Set the phase shift}" --explicit
python3 "$src/check.py" --out "$out/floor" \
  --corner ss --temp 125 --volts 3.0 --ps 200 --load-pf 0.4
python3 "$src/check.py" --out "$out/replay" \
  --corner ss --temp 125 --rail "$rail" --skew-ns "${SKEW_NS:?Set the clock skew}" --ps 200 --load-pf 0.4
```

## Bitline test

The replay takes `time_ns` and the first 16 columns of `min_V` from a five-cycle power solve. It uses the single macro with the lowest local differential supply. Confirm the selected bank's clock offset against the timing report. The normal test starts each wordline at 10 ns plus skew, then every 40 ns. For phase stress, shift the edge onto the measured supply minimum. Verify the alignment against the recorded trajectory.

Each bitline uses the six-transistor cell and the library's actual transfer and precharge devices. In the fast model 63 unselected zeros and 64 unselected ones share identical voltages. Their transistor multiplicities represent the parallel loads. `--explicit` also runs an ordinary 128-cell column to cross-check that reduction. Checks cover opposite writes, read polarity and disturbance, held levels, unselected-cell retention, a shorter pulse, a weaker write source, and timestep sensitivity. The 1 ns differential is a diagnostic at the mux node. There is no claim of a characterized sense threshold.

These are synthetic operations over an imposed supply trace. The first cycle can be a read or write even when the power solve recorded a write. The wordline timing, 25 fF sampling load and 120 Ω write pull are approximations. The test does not recreate the internal decoder, sense amplifier timing, distributed wiring, statistical mismatch, feedback into the grid or lifetime behavior.

## Full macro

`loads.py` examines all 128 Q outputs. Each load estimate sums the reported SPEF wire capacitance and the largest corresponding input capacitances across the three standard-cell libraries. It requires SPEF with pin capacitance excluded. The check fails if a load exceeds the chosen test value. This comparison does not model distributed wire resistance or switching aggressors.

`check.py` uses the complete, unmodified transistor schematic. The two writes target complementary addresses and data. Each read must return the expected byte and meet 30% and 70% logic levels throughout 15–24 ns after the relevant edge. The commands above use a 40 ns clock, 23 ns high phase, 200 ps edges and 400 fF on every Q. The test does not initialize stored data. It records the first simulator sample after which all eight outputs remain in the expected logic ranges through +24 ns. This sample gives a settling estimate at the chosen timestep. Use static timing analysis for path qualification.

Compare the 3.0 V constant case and the recorded supply at the same load and slow, hot transistor corner. The replay shifts the time axis so the selected bank's first modeled clock rise occurs at 12 ns in the deck. It holds the initial voltage before the capture, includes four commands and checks that the lowest supply is in the test window. It compares the ngspice rail at solver and original sample times, with a 0.6 mV maximum error. The macro sees one differential supply and ideal command inputs referenced to that supply. This is a one-way replay. The workload that created the droop need not match the readback sequence. There is no spatial variation inside the macro, extracted internal wiring, statistical mismatch or coupled feedback into the grid.

Allow time for ngspice to order the full matrix. A run is complete only after a valid `result.json` and `passed=true`. The default sparse solver can have a long startup time. The optional KLU solver can take much longer after startup.
