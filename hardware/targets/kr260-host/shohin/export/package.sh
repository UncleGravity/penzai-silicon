#!/bin/bash
set -euo pipefail
recipe=$(cd "$(dirname "$0")" && pwd)
export R=$PWD P="$PWD/artifacts/studies/shohin-p4-2026-12-15" W=${1:?Provide the scratch directory containing reports}
export PYTHONDONTWRITEBYTECODE=1
out=${2:?Provide fresh destination}
[[ ! -e "$out" ]]
cmp "$W/expected.sha256" "$W/remote.sha256"
mkdir -p "$out"/{firmware,evidence}
cp -R "$recipe" "$out/recipe"
cp "$W"/{sources.json,expected.sha256,remote.sha256,vivado.log,host-check.log} "$out/evidence/"
cp "$recipe/README.md" "$out/README.md"
for profile in bringup centered; do
  d="$W/reports/$profile"
  app="shohin-$profile"
  python3 -B "$recipe/audit.py" "$profile" "$d"
  ev="$out/evidence/$profile"
  mkdir -p "$ev"
  cp "$d"/*.rpt "$d"/*.tsv "$d"/*.ibs "$d"/*.bit "$d"/*.sha256 "$d"/*.json "$ev/"
  dir="$out/firmware/$app"
  mkdir -p "$dir"
  cp "$d/$app.bit.bin" "$dir/"
  chmod 0644 "$dir/$app.bit.bin"
  sed "s/@FIRMWARE_NAME@/$app.bit.bin/g" "$recipe/penzai.dts" > "$ev/$app.dts"
  dtc -@ -O dtb -o "$dir/$app.dtbo" "$ev/$app.dts"
  [[ $(fdtget "$dir/$app.dtbo" /fragment@0/__overlay__ firmware-name) = "$app.bit.bin" ]]
  [[ $(fdtget "$dir/$app.dtbo" /fragment@0/__overlay__/zyxclmm_drm compatible) = "xlnx,zocl" ]]
  [[ $(fdtget "$dir/$app.dtbo" /__fixups__ fpga_full) = "/fragment@0:target:0" ]]
  [[ $(fdtget "$dir/$app.dtbo" /__fixups__ zynqmp_reset) = "/fragment@0/__overlay__:resets:0 /fragment@0/__overlay__:resets:8 /fragment@0/__overlay__:resets:16 /fragment@0/__overlay__:resets:24" ]]
  printf '{"shell_type":"XRT_FLAT","num_slots":"1"}\n' > "$dir/shell.json"
done
if cmp -s "$out/firmware/shohin-bringup/shohin-bringup.bit.bin" "$out/firmware/shohin-centered/shohin-centered.bit.bin"; then
  echo "Error: bridge images must differ" >&2
  exit 1
fi
cd "$out"
find ./evidence ./firmware ./recipe ./README.md -type f | LC_ALL=C sort | xargs shasum -a256 > SHA256SUMS
shasum -a256 -c SHA256SUMS > /dev/null
