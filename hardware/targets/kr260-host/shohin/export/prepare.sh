#!/bin/bash
# Prepare a local Vivado export. Does not access any device.
set -euo pipefail
recipe=$(cd "$(dirname "$0")" && pwd)
export R=$PWD P="$PWD/artifacts/studies/shohin-p4-2026-12-15" W=${1:?Provide a fresh absolute scratch directory}
export PYTHONDONTWRITEBYTECODE=1
[[ $W = /* && ! -e "$W" ]]
mkdir -p "$W/vm"
make host-check SHOHIN_BRINGUP="$W/bringup" SHOHIN_CENTERED="$W/centered" > "$W/host-check.log" 2>&1
cp "$recipe/program.tcl" "$W/vm/"
awk '{ sub(/\r$/, ""); printf "%s\r\n", $0 }' "$recipe/program.bat" > "$W/vm/program.bat"
python3 -B "$recipe/inputs.py"
(cd "$W/vm"; shasum -a256 program.tcl program.bat bringup/* centered/* | LC_ALL=C sort > "$W/expected.sha256")
