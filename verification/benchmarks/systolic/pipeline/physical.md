# Physical implementation of the pipeline

The [banked route](../delivery/banked/reproduce.md) adds eight accumulator
clock gates to Guard. The tables here compare the underlying schedules.

## Area and clock loading

[Mapped results](mapped.csv) count standard cells before placement, excluding SRAM and pads. Each build has sixteen 1 KiB SRAM macros. The check follows each gated clock back to falling-edge enable registers and verifies that each SRAM takes the main clock.

* `early → wide` adds the second SRAM read with no extra state.
* `wide → dual` stores a snapshot for the scaler, adding 962 FP registers and one link register.
* `dual → cache2` keeps a second row of partial sums locally, adding 511 FP registers and saving 13 link registers.
* `cache2 → fast2` moves 961 registers onto the metadata clock. It has the same state count and can refill the FIFO while consuming an entry.
* `fast → guard` isolates 961 handoff registers from 384 metadata registers with one additional falling-edge enable. It uses the existing pending signal and preserves every payload write enable.

The `fast2` design maps to 1.008 mm², up 16.8% from [sync](../dual/repair.md). Standard cells have 2.160 mm² of sites available after SRAM placement, access gaps and fixed taps. The placer reports a 53% minimum density after allowing for pin access. All three runs target 55% with the same die, SRAM locations, supply grid and 25 MHz constraints.

## 25 MHz results

All three variants pass all nine extracted corners. Native OpenROAD checks found no routing, antenna, internal transition, load or fanout violations. Routed area includes buffers and diodes and excludes SRAM, pads, taps and fillers.

| Worst margin or area | One read (`fast`) | Two reads (`fast2`) | Dedicated clock (`guard`) |
|---|---:|---:| ---: |
| Routed logic | 1.209632 mm² | 1.214455 mm² | 1.237265 mm² |
| Setup | +2.021 ns | +2.656 ns | +2.619 ns |
| Hold | +79.3 ps | +78.4 ps | +78.7 ps |
| Clock gate hold | +1.368 ns | +1.112 ns | +0.882 ns |
| Clock pulse width | +10.409 ns | +10.412 ns | +10.617 ns |
| Forward setup / hold | +16.01 / +15.26 ns | +16.01 / +15.53 ns | +16.11 / +15.93 ns |
| Return setup / hold | +14.83 / +5.24 ns | +16.34 / +5.18 ns | +15.80 / +5.01 ns |

The link rows use a 5 pF pin fixture and exclude the board channel. All eleven return pads meet the 5 ns pad limit. The slowest external transition is below 2.806 ns in all three layouts. Internal signals retain the 1.5 ns target. See the [supply checks](power.md) for the separate voltage assessment.

## Two reads per clock (`fast2`)

The first detailed route had 169 antenna nets and negative hold slack. Of 113 short data paths at fast process and maximum wire RC, 101 launched on the paired row and ended on the metadata clock. Two small clock buffers after the pair gate moved the worst path in this group from −72 to +94 ps. Only the 336 paired-row flip-flops gain those two stages. A separate leaf for a remote bank-1 write-data flip-flop keeps its parent and depth.

| Site list | Other changes | Antenna nets remaining |
|---|---|---:|
| [1](fast2-1.tcl) | Upgraded ten drivers, split five loaded signals, delayed 75 data endpoints, moved one XOR for pin access, removed six excess diodes and added 177 at failing inputs. | 11 |
| [2](fast2-2.tcl) | Upgraded three drivers, shared a midpoint buffer on the long NOR3 connection, delayed 68 endpoints and placed 12 diodes. | 3 |
| [3](fast2-3.tcl) | Delayed two endpoints and protected three long wires. | 0 |

## One read per clock (`fast`)

The first detailed route had 151 antenna nets and two failing hold endpoints. All 6,303 flip-flop and SRAM clock endpoints keep the same source, buffer depth and drive sequence.

| Site list | Local changes | Antenna nets remaining |
|---|---|---:|
| [1](fast-1.tcl) | Upgraded six drivers, split four long or loaded signals, delayed 51 endpoints and added 164 diodes. | 16 |
| [2](fast-2.tcl) | Upgraded one driver, delayed 13 endpoints and added 18 diodes. | 1 |
| [3](fast-3.tcl) | Delayed one endpoint and moved two diodes onto the affected Metal3 segment. | 0 |

## Separate snapshot gate (`guard`)

This is `fast` with a falling-edge enable register for 961 handoff bits. The metadata tree drops from 1,345 to 384 sinks. MAC, pair and FP stay at 920, 336 and 1,678. The die, supply grid, SRAM placement, pads and 25 MHz constraints are unchanged.

The first route had 155 antenna nets and 371 failing hold paths at the fast process with maximum wire RC. Of those, 353 ended in the snapshot bank. The first repair taps the same clock branch two buffers earlier for the snapshot gate alone. This moved worst MAC-to-snapshot hold from −184 to +207 ps. Four short snapshot-to-FP paths received local delay in the same repair. All 6,304 clock sinks retain their original source and buffer sequence after their respective gates.

| Site list | Local changes | Antenna nets remaining |
|---|---|---:|
| [1](guard-1.tcl) | Advanced the snapshot clock, upgraded 15 drivers, split four signals, delayed 31 data endpoints and placed 167 diodes. | 16 |
| [2](guard-2.tcl) | Delayed three endpoints and placed 17 diodes. | 2 |
| [3](guard-3.tcl) | Upgraded one driver and protected two Metal3 nets. Rerouting exposed two different nets. | 2 |
| [4](guard-4.tcl) | Protected the two remaining inputs, including one on a metadata clock branch. | 0 |

The dedicated clock costs one flip-flop at synthesis. The placed and routed design uses 2.28% more logic area than `fast`, including changes to the clock tree and timing repairs.

## Reproduce

Use Bash from the repository root in the [pinned physical shell](../dual/repair.md#replay). The build checks for at least 40 GiB free. Start each run in a fresh directory.

```bash
set -eu
base=verification/benchmarks/systolic
work=$(mktemp -d)
build_pipeline() {
    local mode=$1 dst=$2 src="$2-rtl"
    shift 2
    python3 "$base/pipeline/stage.py" "$mode" "$src"
    python3 "$base/dual/route32.py" --build "$dst" "$@" \
        --engine "$src/fp32_matmul_engine.sv" \
        --arbiter "$src/fp32_bank_arbiter.sv" \
        --endpoint "$src/fp32_matmul_endpoint.sv"
}
```

For the full synthesis table, use this optional loop.

```bash
modes=(sync split stream early wide buffer dual cache cache2 fast fast2 guard)
for mode in "${modes[@]}"; do
    build_pipeline "$mode" "$work/map/$mode" --synth-only
done
python3 "$base/pipeline/mapped.py" "${modes[@]/#/$work/map/}" > "$work/mapped.csv"
diff "$base/pipeline/mapped.csv" "$work/mapped.csv"
```

For any of the three routed prototypes, start directly from the helper above. Each repair list checks its input DEF hash. If the layout changes, regenerate the affected placements before proceeding.

| Build | SHA-256 of `route/06-yosys-synthesis/chip_top.nl.v` |
|---|---|
| `fast` | `196d7db11fd637773c5b000866c1487d2392c84c4200276b9aa54d0ea18eea97` |
| `fast2` | `84e5037f3bf0757af72c940cab8e081aaffc0a505eeb88842e504c8384a22886` |
| `guard` | `9e73b997ed734dc8e287ec11d9725395540fb848cb41f2f6004268c998df17d6` |

```bash
mode=guard  # or fast, fast2
stages=(second third fourth)
gate_check=()
if [[ $mode == guard ]]; then
    stages+=(fifth)
    gate_check=(--snapshot)
fi
b="$work/$mode"
build_pipeline "$mode" "$b" --density 55
python3 "$base/dual/finish32.py" --build "$b"
layout="$b/first"
i=1
for name in "${stages[@]}"; do
    python3 "$base/dual/local32.py" --build "$b" --source "$layout" \
        --out "$b/$name" --sites "$base/pipeline/$mode-$i.tcl"
    layout="$b/$name"
    i=$((i+1))
done
python3 "$base/dual/check32.py" --build "$b" --layout "$layout" "${gate_check[@]}"
python3 hardware/targets/gf180-asic/profile2-fp32/backend_signoff.py \
    --build "$b" --layout "$layout" --to KLayout.StreamOut
```

The engineering GDS in `$b/backend-final/final/gds/chip_top.gds` supports metal-width measurements. This run stops before XOR, fill, foundry rule checks, LVS or wafer.space precheck.
