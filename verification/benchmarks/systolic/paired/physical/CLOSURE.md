# Streamed full-chip route

This is the two-row streamed engine on the 25 MHz ASIC pin interface. The
16 SRAM macros, bond-pad positions, die outline and clock constraints are
unchanged. The routed design includes local input buffers, stronger drivers
on long wires, short data delays before the fastest registers, and antenna
diodes in reclaimed filler sites. The logic occupies 0.97237 mm² excluding
SRAM, I/O, filler and tap cells.

| Full-chip check | Result |
|---|---:|
| Setup / hold across nine extracted corners | +7.456 ns / +81.8 ps |
| Minimum clock-gating hold / pulse width slack | +1.232 ns / +10.596 ns |
| Forward / return setup on the 5 pF pin fixture | +16.10 ns / +15.32 ns |
| Forward / return hold on that fixture | +15.42 ns / +5.29 ns |
| Worst forward receiver / return driver input transition | 0.537 ns / 0.211 ns |
| Internal slew, capacitance and fanout violations | 0 |
| OpenROAD detailed routing and antenna markers | 0 |
| KLayout antenna markers and Magic/KLayout geometry differences | 0 |
| KLayout layout and density violations | 0 |
| Backend LVS errors and illegal overlaps | 0 |
| Supply pin occurrences connected | 307,952 of 307,952 |
| Stock Magic MSLOTMT.1 reports | 28,419 in 72 stock pad regions |

The independent [layout extraction](../../../../physical/README.md)
found 12 raw source/drain property differences in the I/O library and
no connectivity differences. Applying the existing orientation check
in a scratch netlist matched all 36,859 devices and 36,195 nets.

The stock Magic report is byte-identical to the V1 bond-pad report.
All flagged top metal falls inside the pad exclusion and matches the
stock library. The strict zero-finding check remains open. V1's acceptance
applies only to its own release files.

Use the [coupled power results](../power/nonlinear.md) to size the next
board's supply. The 3.285 V stress case falls below the 3.0 V floor.

The output pad driver has a 5 ns Liberty transition limit. The 1.5 ns
project limit applies inside the chip. The retained board loads pass but
leave only 21 ps at the output of return bit 7 in the slow corner. That
result depends on the older board's load estimates.

The [equivalence check](../../../../formal/profile2_equivalence.py) matched
all 4,813 state bits across RTL, synthesis and the routed logic, with SRAM
responses treated as shared inputs. Powered gate simulation exercised all
five weight formats, accumulation, the two-chip bus and Penzai bridge
recovery. The separate startup test ran 32 randomized boots with 128
sequences each.

The reset synchronizer chain has 179 ps minimum hold margin. Internal
release has 765 ps. The raw asynchronous input misses the artificial
zero-delay synchronous setup check by 5.48 ns. The [reset protocol](../../../../../docs/spec/physical-link.md)
holds reset through four rising edges and allows four settling clocks.
The previous host launch and neighboring channel delays give a positive
estimate under this protocol. Recheck the actual reset path on a new PCB.

## A load budget for a new board

Aim for **12 pF or less per return output**, including the bond wire, package,
routing, receiver and any test fixture. Use **13 pF worst case** as an initial
screen. The slow-corner pad itself contributes another 3.717 pF internally.
The [load sweep](return_loads.csv) uses all eleven outputs, nine extracted
corners and the same delay and slew models as the standard pad check.
The worst transition is 4.435 ns at 13 pF. At 13.5 pF it just exceeds
the 4.5 ns target for 10% headroom.

These are lumped-load estimates at the die pins. The raw OpenSTA maximum
can include slow-mode arcs even on fast-mode outputs. Some internal driver
ramps fall below the first characterized input slew of 80 ps, including
the output that sets the limit in this sweep. Check the actual traces,
receiver, reflections, power and simultaneous switching once a board exists.

## Replay

Run at the repository root in the pinned physical shell with GF180MCU D
PDK 18519922. Use an empty scratch directory with 40 GiB available and
set `openroad26q4` to the OpenROAD 26Q4 executable.

```sh
scratch=$(mktemp -d)
study=verification/benchmarks/systolic/paired/physical
build="$scratch/streamed"

# Existing local engineering archive, when available
python3 "$study/prepare_streamed.py" --build "$build" \
  --archive build/verification/systolic/paired-d52d410/streamed.tar.gz

python3 "$study/close_streamed.py" --build "$build" \
  --out "$scratch/closure" --openroad-tcl "$openroad26q4"

layout="$scratch/closure/step-4"
python3 "$study/return_loads.py" --build "$build" --layout "$layout" \
  --out "$scratch/load-sweep" --openroad-tcl "$openroad26q4" \
  > "$scratch/return_loads.csv"
```

The archive is local. A freshly reproduced streamed build including the
[local hold step](README.md) can also supply `$build`. In that case, skip
`prepare_streamed.py`. The seed and both intermediate DEF hashes must match
before site-specific changes are applied. Recompute the sites for any
different routing result. The measured final DEF SHA-256 is
`de76ed793f19bc3dbc64a23788a521814b1a256a26a4d735a394e7976ec65f0a`.

To recheck an existing layout, pass `--review-only "$layout"` instead of
`--out` to `close_streamed.py`. It refreshes extraction, static timing,
clock-gate, fanout, pin and pad reports. Package and power analysis, mask
verification, logical equivalence and powered simulations run separately.
