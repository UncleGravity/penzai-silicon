# Return data damping

**Start the next carrier at 68 Ω** between J1 and the eight data receiver
inputs. This eliminated the simulated excursions below −0.3 V in the
[Q8 readback](return-replay.md) cases below. The original board has
47 Ω at R83, R90, R91, R92, R93, R84, R94 and R95 in bit order. All use
the same 0402 footprint as R82, an existing 68 Ω part (C25131).

| Source | Ω | Min V | Max V | Longest below −0.3 V (ns) | Added rise (ps) | Added fall (ps) |
|---|---:|---:|---:|---:|---:|---:|
| Low | 47 | −0.362 | 3.497 | 0.451 | — | — |
| Low | 68 | −0.132 | 3.356 | 0.000 | 97 | 160 |
| Low | 68.68 | −0.130 | 3.354 | 0.000 | 100 | 165 |
| High | 47 | −0.379 | 3.533 | 0.463 | — | — |
| High | 68 | −0.143 | 3.392 | 0.000 | 93 | 164 |
| High | 67.32 | −0.145 | 3.393 | 0.000 | 89 | 158 |

The table shows receiver pin extrema across the byte. Added time is
the largest change on any bit relative to its matched 47 Ω control,
at 2.0 V rising and 0.8 V falling. Each input crossed 0.8, 1.5 and
2.0 V once per transition. All DC and current checks passed.

Core extrema moved by less than 0.2 mV. The low supply still gives
2.956–3.488 V, the high supply 3.007–3.560 V. The deepest dip comes
before data switching, so series damping cannot recover that margin.

Each run changes only the eight data resistors on the existing route.
The −1% high and +1% low runs probe ringing and delay respectively,
with all eight parts varied together. Test the actual carrier geometry,
receiver limits and complete FPGA timing separately.

## Reproduce

Use the [return setup](return-replay.md) and retain the completed
split Q8 `ff-data` index 0 cases under `POWER_OUT`. These provide the
original decks, captured activity and 47 Ω controls. Run in the same
shell with the power paths on `PYTHONPATH`. Low uses 12 ps maximum steps
and high uses 10 ps. Append `--report` to compare a saved pair.

```bash
check=verification/benchmarks/systolic/pipeline/damping.py
out=$(mktemp -d)
python3 "$check" low 68 "$out/low"
python3 "$check" high 68 "$out/high"
python3 "$check" low 68.68 "$out/low-plus"
python3 "$check" high 67.32 "$out/high-minus"
```
