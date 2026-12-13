# Two-row physical study

For the selected V2 layout, see the [repaired full-chip results](CLOSURE.md).
The measurements below compare both engines before the final route repairs.

## Can this run at 25 MHz?

The first routes used the same pad sites, SRAM placement, power grid,
40 ns clock and phase gates. Both had zero native routing DRC markers.
The release has already had electrical repairs, so compare its area
and timing to the prototypes with that distinction in mind. Area is
standard-cell logic only. The die outline and 16 SRAM macros are fixed.

| Design | Synthesized mm² | Routed mm² | Setup | Hold | Antenna nets |
|---|---:|---:|---:|---:|---:|
| Hardened release | 0.760 | 0.901 | +6.103 ns | +54 ps | 0 |
| Streamed, first route | 0.828 | 0.931 | +7.417 ns | −129 ps | 194 |
| Cached, first route | 0.891 | 1.006 | +7.037 ns | −21 ps | 211 |

The first streamed route missed hold at five controller-to-metadata
registers. Nine buffers and seven neighboring signal reroutes brought
the minimum to **+18 ps** without moving clocks or losing setup slack.
The cached trial added 13 buffers for ten failing and three borderline
endpoints. It also changed 41 clock wires, so its **+5 ps hold** includes
the effect of rerouting. Both experiments have zero native DRC markers.
Neither fixes the long-net or antenna findings.

All timing figures are minima across nine voltage, temperature and
wire corners. The checks include clock gating and pulse width.
RTL, synthesized logic and routed gates matched at the register and
macro boundaries. The powered gate tests cover startup, a single
package and two packages sharing the link.

Both first routes need electrical work. The streamed layout had 1,395
slow internal pins on 243 nets at the worst library corner, versus
1,245 pins on 234 nets for cached. All 63 and 37 over-capacitance nets,
respectively, are among the slow nets. Clock and reset fail pad fanout
on both, and VALID also fails on cached. Pin timing is positive on the
5 pF fixture, but that check fails its 1.5 ns transition limit.
The worst forward and internal return-buffer input transitions were
1.493 / 1.732 ns streamed and 3.207 / 1.588 ns cached.

[First-route metrics](physical.csv) ·
[Hold experiments](local_hold.csv) ·
[Physical replay](README.md)


## Reproduce

Use the full physical shell at the project root with the pinned GF180MCU D PDK (18519922), LibreLane 3.1.0rc1, Yosys 0.71 b4c586fd and OpenROAD 26Q4. The run kept the shell’s 26.4.post5 Python OpenDB adapter for Python steps and selected 26Q4 for Tcl with `--openroad-tcl`. The bundled 26.4.post5 Tcl binary hit PAD-0001 in the original pad ring. Keep 40 GiB free and use a new output directory.

```sh
study="$trial/physical"
scratch="$out"
python3 "$study/physical.py" --engine "$ENGINE" \
  --out "$scratch/physical" --openroad-tcl "$openroad26q4" \
  --release build/asic/profile2-lean-18519922-mask05/candidate > "$scratch/physical.csv"
```

Use `out`, `ENGINE` and `trial` from the [staging commands](../README.md#reproduce). Set `openroad26q4` to the absolute path of the 26Q4 executable. Omit `--release` when the original routed release is unavailable. This leaves the routed baseline columns empty. To reprint the CSV after a run, use `--report-only --out "$scratch/physical"` with the same optional release path.

Each variant uses its own source copy. The baseline uses the unmodified engine. The streamed variant uses the provided RTL with `OVERLAP=1`, and cached uses `OVERLAP=0`. The two alternatives keep the pad ring, 16 KiB SRAM, clock gates, and timing constraints of the hardened design. Both use the first full detailed route before post-route antenna repair. The replay disables repeated post-route diode insertion in each temporary config. It inserts the standard decap and filler cells on the saved first route, then runs the project's signoff, phase gate and host pin checks. Signoff failures appear in the CSV. An incomplete report stops the measurement.

Area sums typical Liberty cell areas for logic including buffers and diodes. IO, SRAM, taps, fillers and decaps are excluded. The baseline routed figures refer to the repaired release. Both alternatives are initial routes before final electrical and hold repairs. The 25 MHz check covers three PVT points across three extracted RC corners with 40 ns period, 23 ns high time, 0.25 ns uncertainty and 0.95/1.05 timing derates. Host checks use zero flight time and provisional 5 pF loads. A future board and its package need a separate model.

## Supplemental hold experiment

Run this after the first route with the same tools. Use the new `localroute` directory and leave `drt0` available for matched comparisons.

```sh
python3 "$study/local_hold.py" "$scratch/physical/streamed" \
  --openroad-tcl "$openroad26q4" > "$scratch/streamed-hold.csv"
python3 "$study/local_hold.py" "$scratch/physical/cached" \
  --openroad-tcl "$openroad26q4" > "$scratch/cached-hold.csv"
```

The replay recipe was checked against the recorded sites and DEF hashes.
Rebuilding the whole route may produce a different DEF. The independently
verified results here refer to the saved netlists and layouts.

The replay checks the original DEF digest before it reuses measured register names and empty sites. A different DEF requires finding the short endpoints and available sites again. The experiment inserts GF180 `buff_2` cells on data inputs and makes an incremental route with seed 42 and three threads. The streamed trial adds nine buffers to five data inputs. It retains the new wires and seven neighboring signal reroutes, restores other original wires including clock branches, and rebuilds the database. The cached trial adds 13 buffers to the ten violating data inputs and three others with less than 5 ps of slack. It keeps the incremental router’s result, including changes to 41 clock wires. Both repeat the same checks. Read the results in `local_hold.csv` separately from `physical.csv`. The supplemental tests measure timing repair feasibility. Neither variant has undergone final antenna and electrical repair.


## Independent checks of the routed logic

Use the staged sources that match each implementation. The V2 checker
expects exactly 4,813 registers. Staging the cached design selects 5,325 and retains one-to-one register matching,
unconstrained inputs, clock checks and powered pin checks.

```sh
for variant in streamed cached; do
    build="$scratch/physical/$variant"
    layout="$build/drt0"
    make -C "$out/$variant" verify-equivalence PROFILE2_BUILD="$build" PROFILE2_LAYOUT="$layout"
    make -C "$out/$variant" sim-gate GATE_NETLIST="$layout/chip_top.pnl.v"
    (cd "$out/$variant" && python3 verification/sim/run_fp32_chip.py --startup \
        --netlist "$layout/chip_top.pnl.v" --output build/check/startup)
done
```

To check the hold experiment, change `layout` to `"$build/localroute"` and
use fresh test and equivalence output directories.

Gate simulation checks functional behavior. Static timing uses the extracted
wire parasitics. [Supply replay](../power/README.md) uses the same powered
gate netlists.
