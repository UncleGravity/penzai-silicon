# Conservative schedule checks

Run inside the silicon development shell from the checkout root. Set `PDK_ROOT` to the directory containing `gf180mcuD`. Set `p` to this directory, `tree` to the staged V2 source tree, `build` to its hardening directory and `layout` to its routed candidate with completed signoff results. The bridge tests use the neighboring Penzai checkout. The tested revision was `ac67ccf33b722097ed9b1f7a45d6b3bde9854276`.

```sh
c=$(mktemp -d)
python3 "$p/prepare.py" "$tree" ../penzai "$c"
bash "$p/run.sh" "$c" rtl smoke startup 2 4 8
bash "$p/run.sh" "$c" gate "$layout/chip_top.pnl.v" smoke startup 2 4 8 \
  bridge bridge-slow recovery recovery-slow
python3 "$p/slow_sta.py" "$build" "$layout" "$c/slow-sta" --banked
for n in 2 4 8; do cmp "$c/rtl-$n/array.json" "$c/gate-$n/array.json"; done
```

The temporary overlay copies test fixtures only. Arrays compare each package's distinct 2×16×64 Q4 or Q8 job with two serial single-row jobs using the same weights. All host writes finish before any launch. Packages may compute concurrently. Outputs are read in reverse slot order. The test compares exact FP32 bytes, counts second-row clock edges and times transfers plus execution from after INFO through final readback. The ordinary single-chip smoke test separately exercises concurrent writes at 25 MHz.

The Penzai bridge runs at 100 MHz with quarter-cycle dividers 1 and 2. The slow fixture checks a 43/37 ns link, a 121 ns startup guard, four reset clocks and four settling clocks. Its watchdog covers the same 12,500 link clocks as the original. Launch and sample phase shifts remain fixed. The bridge replays known answers, five startup interruptions, 12 transaction faults and a five-format accumulation with readback after every stage. That accumulation reloads every format for each single-row job. The array workload keeps each package’s weights resident.

Extracted STA reuses the published layout's exact timing inputs, apart from a local 80 ns die-only constraint. The virtual forward edge stays half a cycle from the nominal link rise and the return edge stays at zero. The fixture uses 5 pF and zero flight time. Host board timing and power integrity need separate checks. Omit `--banked` only for the original five-clock Guard control.
