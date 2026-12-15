# Rebuild the banked accumulator experiment

From the checkout root, enter the [physical shell](../../dual/repair.md#replay)
with `nix develop --command bash`. Use the pinned PDK and a fresh working directory. Keep at least 40 GiB free for routing.
The full power replay also needs calibration inputs and space for scratch waveforms.
The default chip and the tapeout artifacts are separate from this experiment.

## RTL and formal checks

```bash
set -eu
export PDK_ROOT="$PWD/artifacts/pdk-18519922" PDK=gf180mcuD
base="$PWD/verification/benchmarks/systolic"
p="$base/pipeline"
d="$base/delivery/banked"
f="$PWD/hardware/targets/gf180-asic/profile2-fp32"
scratch=$(mktemp -d)
tree="$scratch/tree"
build="$scratch/banked"
src="$tree/hardware/ip/accelerator"
python3 "$p/stage.py" guard "$scratch/ref"
python3 "$p/stage.py" banked "$tree" --tree
python3 "$p/regress.py" "$tree" exact --sync "$scratch/ref" --seeds 803 131 29725 20261213 -j 3
bash "$p/proof/run.sh" "$scratch/proofs"
cp "$src/core/fp32_matmul_engine.sv" "$scratch/proofs/"
(cd "$scratch/proofs" && sby -j 2 banked.sby)
```

The standard suite checks bank ownership, operand fetch and scale ordering.
The extra proof toggles both edges, checks the group and destination for
every scaler retirement and covers one- and two-row panels. It assumes the
documented launch and width rules. The proof excludes load operations. The RTL regression also checks
load, activation and retirement writes through stalls and resets.

## Hardening

```bash
python3 "$base/dual/route32.py" --build "$build" --density 55 \
  --engine "$src/core/fp32_matmul_engine.sv" \
  --arbiter "$src/platform/fp32_bank_arbiter.sv" \
  --endpoint "$src/platform/fp32_matmul_endpoint.sv"
python3 "$p/mapped.py" "$build"
python3 "$base/dual/finish32.py" --build "$build"
layout="$build/first"
i=1
for stage in second third fourth fifth; do
    python3 "$base/dual/local32.py" --build "$build" --source "$layout" \
        --out "$build/$stage" --sites "$p/banked-$i.tcl"
    layout="$build/$stage"
    i=$((i + 1))
done
small="$build/refill"
python3 "$d/refill.py" --build "$build" --source "$layout" --out "$small"
for target in "$layout" "$small"; do
    python3 "$base/dual/check32.py" --build "$build" --layout "$target" --banked
    python3 "$tree/verification/formal/profile2_equivalence.py" \
      --build "$build" --layout "$target" --out "$target/equiv"
done
python3 "$d/compare_rcx.py" "$layout" "$small"
```

The synthesis SHA-256 is `2d7f8d425c6b27a15253abff114171e43e8e80c1f92f555ff0b4cbf35c02ddef`.
Each site list checks the input DEF hash. Regenerate the physical repairs
if a different route changes the coordinates.

| Pass | Changes | Remaining antenna nets |
|---|---|---:|
| Initial | Standard Guard flow, 437 negative hold endpoints at fast process and maximum wire RC | 151 |
| [1](../../pipeline/banked-1.tcl) | Moved snapshot and metadata gate inputs two buffers earlier. Restored four characterized register sizes and repaired local loads. | 22 |
| [2](../../pipeline/banked-2.tcl) | Split a remote clock leaf at equal depth. Added data delay and protected exposed wire segments. | 2 |
| [3](../../pipeline/banked-3.tcl) | Added one last data delay and two diodes. | 1 |
| [4](../../pipeline/banked-4.tcl) | Moved two diodes onto the affected Metal2 segment. | 0 |

## Filler comparison and powered replay

```bash
python3 "$f/backend_signoff.py" --build "$build" --layout "$layout" --to KLayout.StreamOut
python3 "$f/backend_signoff.py" --build "$build" --layout "$small" \
    --out "$build/refill-backend" --to KLayout.StreamOut
mixed_gds="$build/backend-final/final/gds/chip_top.gds"
small_gds="$build/refill-backend/final/gds/chip_top.gds"
bash "$d/fill_drc.sh" "$build" "$mixed_gds" "$scratch/mixed"
bash "$d/fill_drc.sh" "$build" "$small_gds" "$scratch/small"
python3 "$d/compare_gds.py" "$mixed_gds" "$small_gds" \
    "$scratch/mixed.lyrdb" "$scratch/small.lyrdb"
python3 "$d/check_density.py" "$build/resolved-config.json" "$mixed_gds" "$scratch/mixed-density.lyrdb"
python3 "$d/check_density.py" "$build/resolved-config.json" "$small_gds" "$scratch/small-density.lyrdb"
export POWER_BUILD="$build" POWER_LAYOUT="$layout" REFILL_DEF="$small/chip_top.def"
```

For both netlists use the [bridge, array and half-rate checks](replay/README.md)
with the corresponding layout. Then use the [power replay](power.md) on the
mixed layout with the split DEF to verify capacitor placement by zone.
The focused comparison checks GDS before dummy fill. The separate density
run adds the seal ring and dummy fill to temporary copies. Full manufacturing
signoff remains separate.
