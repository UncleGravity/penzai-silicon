#!/bin/bash
# Use the current PCB and BOM with the recorded host and module models.
set -euo pipefail
export REPO=$PWD
board="$REPO/hardware/boards/shohin"
tools="$REPO/artifacts/boards/shohin/review/fit"
src="$REPO/artifacts/studies/shohin-assembly-2026-12-15/fit"
out=$(mktemp -d "${TMPDIR:-/tmp}/shohin-fit.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
echo "794e0ac01df31d03b18107d996b67aa56709c223a73d5573c25f175380b83bd7  $src/SHA256SUMS" | shasum -a256 -c -
python3 -B "$board/revision.py"
bash "$tools/check_fit.sh" "$board/shohin.kicad_pcb" "$out/fit" "$board/bom.csv"
python3 -B "$tools/report.py" "$board/shohin.kicad_pcb" "$out/fit/run" "$out/report"
mkdir -p build/boards/shohin/fit
cp "$out/report/"* build/boards/shohin/fit/
