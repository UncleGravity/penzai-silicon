# Advancing the scaler clock

A small change in when the scaler draws current is worth a routed trial. At the worst falling edge of the detailed Q8 write (113.85 ns), the scaler bank clocks **1,678 registers**. None of those register outputs change on that edge. Its clock tree and internal register currents account for 397 mA of 473 mA in the modeled core at 113.845 ns, before supply rescaling. Link clocks contribute 73 mA. No input data bit changes at that fall. Current shares alone cannot assign the dip to a particular block because the package and local capacitance store energy.

We moved the scaler's clock and internal register current waveforms earlier together, preserving their shapes, per-cycle charge and mesh locations. Logic, SRAM, host activity and pad launches stayed fixed. The 5 ps supply model includes the routed grid, metal resistance at 1.28×, 10% current allowance for logic and clocks, and receiver current feedback. These are **sensitivities** on the original guard layout. Clock loads, wire delay, logic switching times and neighboring branches can change in a real reroute.

## Five write windows

The [Q2, Q4 and Q8 captures](fp_writes.csv) use Cu wires, a 3.446 V core source with ±0.5% total tolerance, I/O at 3.3165 V and SRAM profile index 2. Q8 uses aligned launches and the other windows use routed launches. The minimum and peak can come from different times and sites.

| Scaler advance | Core minimum | Core maximum | Lowest SRAM terminal |
|---:|---:|---:|---:|
| 0 ps | 3.013354 V | 3.594847 V | 3.116867 V |
| 250 ps | 3.044463 V | 3.591798 V | 3.122900 V |
| 350 ps | 3.059697 V | 3.590558 V | 3.125253 V |

The worst endpoints are both in the Q8 bank 1 write with the scaler active. At 350 ps earlier, its trough moves from 193.845 to 113.495 ns and its peak remains near 96.8 ns. The snapshot window's own peak increases by 3.3 mV to 3.5774 V. In the original zero-shift Q8 case, the detailed nonlinear model found a minimum 8.7 mV below the reduced estimate and at a different cycle. Check both bounds again on any changed layout.

At the [peak logic switching window](fp_peak.csv), 350 ps earlier raises
the worst point across four combinations from 3.0202 to 3.0412 V. The
lowest point becomes a rising-edge event. On the original write burst,
the [64-case sweep](schedule-rails.csv) spans 3.0133–3.5959 V unshifted,
3.0444–3.5929 V at 250 ps earlier, and 3.0596–3.5917 V at 350 ps earlier.

## Five readback cycles

The [Q8 return test](fp_readback.csv) holds the original input pattern and returns `00 00 ff 00 00` starting at clock 620. Both supplies use the same core setpoint and tolerance as above. Low uses gold wires and 3.2835 V I/O, high uses copper and 3.3165 V. These are FF data launches, SRAM profile 0, the original 47 Ω lines and load-specific receiver pulses. Each bit's pulse is measured with its own route and fixed driver rails. The solver applies the original clock-input feedback and return bond coupling. It cannot replace a full nonlinear receiver simulation.

| Scaler advance | Core minimum | Core maximum | Lowest SRAM terminal |
|---:|---:|---:|---:|
| 0 ps | 3.017184 V | 3.579045 V | 3.033174 V |
| 250 ps | 3.022872 V | 3.576763 V | 3.037788 V |
| 350 ps | 3.025146 V | 3.575770 V | 3.039862 V |

**Readback limits the improvement.** At 350 ps earlier, profile 0 sets both extrema across all [four SRAM profiles](fp_readback_grid.csv). Its minimum sits 5 mV short of the 3.030 V design goal. The lowest voltage occurs at 52 ns, 40 ns before the first data transition. On the [powered test](../../../sim/fp32_power.py), the five successive reads are two engine operands, one host read from the inactive bank, then two more engine operands. The low point coincides with the engine's weight read at byte address `0x0618`. The host read of `0x1260` happens a cycle later. Deferring that particular grant cannot directly reduce the earlier dip. Changing earlier grants would require another capture.

Repeating the original 3.440 V mean-logic controls reproduced the [archived endpoints](../pipeline/guard-return.csv) to six decimals. At the same 3.446 V setpoint as the table, sharing the logic energy evenly across cycles gives 3.040448 V at 193.845 ns with no shift. Assigning the same energy to the actual cycles gives 3.017184 V at 52 ns. This comparison uses identical driver, SRAM and board models.

## Is a tighter core source enough?

A [second reduced check](fp_tight.csv) at the same 350 ps advance narrows the total 3.446 V allowance to ±0.25%. It retains ±0.5% on I/O, the original wire choices and the limiting SRAM profiles above. Raising the low endpoint by 8.615 mV lifts the readback minimum by 7.60 mV. Leaving the original high endpoint unchanged would keep the original peaks.

| Core source before inductor | Q8 readback | Q8 bank 1 write during scaling |
|---|---:|---:|
| 3.428770–3.463230 V | 3.025146–3.575770 V | 3.059697–3.590558 V |
| 3.437385–3.454615 V | 3.032746–3.566875 V | 3.067385–3.581627 V |

The smaller allowance clears the target by only 2.75 mV in the reduced model.
[Live pad feedback](return-spice.csv) puts the low point at 3.01625 V with the
original clock, 3.02394 V at 350 ps earlier, and 3.03154 V with both the
advance and tighter source. This leaves just 1.54 mV above the design
goal in that last case. The board would have to hold the **total**
tolerance under load. These tests use the original 47 Ω data lines and
show about −0.35 V receiver undershoot despite correct threshold
crossings. See the [damping comparison](../pipeline/damping.md) for
the proposed board change.

## Timing budget

Extract the [worst crossing paths](fp_margin.csv) on the original nine timing corners. In the table, both clock edges of the entire FP bank move earlier by an identical interval. Each incoming setup and outgoing hold loses that interval. Incoming hold and outgoing setup gain it. Paths within the bank keep their original slack in this approximation.

| FP advance | Into FP setup | Into FP hold | Out of FP setup | Out of FP hold |
|---:|---:|---:|---:|---:|
| 0 ps | 18.770 ns | 79.2 ps | 8.785 ns | 469.5 ps |
| 250 ps | 18.520 ns | 329.2 ps | 9.035 ns | 219.5 ps |
| 350 ps | 18.420 ns | 429.2 ps | 9.135 ns | 119.5 ps |

The limiting FP-to-link path starts at `_53738_/Q` and ends at `_53749_/D` at fast process and minimum wire RC. The original constraints include 250 ps clock uncertainty and 0.95/1.05 timing derates. An additional 5% spread on a 350 ps advance would leave 102 ps on that crossing. This budget applies to **relative** edge movement. Other clocks and data delays must stay fixed.

At nominal process and RC, the clock takes 244 ps from `clkbuf_1_1__f_clk_PAD2CORE/Y` to the FP gate input and 450 ps from `delaybuf_15_link/Y`. At the limiting fast corner these spans shrink to 186 and 342 ps. They suggest trying an earlier tap on the same branch. A direct wire would still have delay and load the parent, which also feeds the snapshot and SRAM branches. Verify those paths, clock gate setup and hold, pulse widths, antenna, electrical limits and all supply corners on the new route.

## Replay

Use the [pipeline power setup](../pipeline/power.md) with the original Guard layout, five write windows and the [readback capture](../pipeline/return-replay.md). Keep the [power environment](POWER.md) and run from the repository root. Each command needs a fresh output directory.

```bash
work=$(mktemp -d)
p=verification/benchmarks/systolic/schedule
export PYTHONPATH="$PWD/$p/../pipeline:$PWD/$p/../dual:$PYTHONPATH"
python3 "$p/fp_margin.py" --out "$work/timing"
python3 "$p/fp_stagger.py" --out "$work/writes"
python3 "$p/fp_stagger.py" q8-readback --out "$work/readback"
python3 "$p/fp_stagger.py" q8-readback --shifts -350 --extra --out "$work/readback-grid"
python3 "$p/fp_stagger.py" q8-readback q8-step_b1-write-fp --tolerance-pct 0.25 --shifts -350 --out "$work/tight"
python3 "$p/fp_stagger.py" q8-readback --mean-logic --shifts 0 --out "$work/mean"
python3 "$p/fp_stagger.py" q8-readback --nominal 3.44 --mean-logic --shifts 0 --out "$work/control"
```

An optional `--extra` adds the low Au and routed high Cu write samples or runs all four SRAM profiles for readback. Supply case names as positional arguments to replay other prepared write windows.
