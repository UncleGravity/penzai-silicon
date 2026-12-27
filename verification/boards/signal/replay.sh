#!/bin/bash
# Re-extract the current KiCad copper. The archived original carrier is a
# calibration case for the composition equations only.
set -euo pipefail
case "${1:-}" in ""|--host) ;; *) echo "usage: $0 [--host]" >&2; exit 2;; esac
export ROOT=$PWD PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE HOST_RESULTS ISOLATED SOLVE
study="$ROOT/artifacts/studies/shohin-link-2026-12-15"
archive="$ROOT/artifacts/boards/shohin"
recipe=3263deb0e4c567d405f3faf7c82953c24df2fe1718d0f3a3596af52a9af0b7f4
echo "$recipe  $study/SHA256SUMS" | shasum -a256 -c -
(cd "$study" && shasum -a256 -c SHA256SUMS >/dev/null)
(cd "$archive/phase1" && shasum -a256 -c "$study/firmware.sha256" && shasum -a256 -c SHA256SUMS >/dev/null)
grep -E 'artifacts/(studies/.*/(fpga|slowhost)/SHA256SUMS|boards/shohin/host(-optimization|-electrical)?\.tar\.gz)$' "$study/inputs.sha256" | shasum -a256 -c -
for profile in fpga slowhost; do
    (cd "artifacts/studies/shohin-p4-2026-12-15/$profile" &&
        grep -E '/(candidate_control|h_periodic|periodic)\.py$' SHA256SUMS | shasum -a256 -c -)
done
if [[ ${1:-} == --host ]]; then
    echo "900655ecf3026bea5629334f88a8ef2e214b9ff442ce9554594b2f1252dc4a69  $archive/ngspice-47-diagnostic" | shasum -a256 -c -
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/shohin-link.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp -R "$archive/review/signals" "$tmp/sim"
cd "$tmp/sim"
bash run.sh "$ROOT/hardware/boards/shohin/shohin.kicad_pcb" centered geometry
mkdir bringup
cp centered/geo.json bringup/
source paths.sh
export BUS=frozen JOBS=${JOBS:-4}
if [[ ${1:-} == --host ]]; then
    python3 -B host_replay.py centered
    export HOST_RESULTS=centered/host.jsonl
fi
for PROFILE in centered bringup; do
    export PROFILE
    cp results/slow-returns.json "$PROFILE/"
    if [[ ${1:-} == --host ]]; then
        if [[ $PROFILE == bringup ]]; then export ISOLATED=centered; fi
        python3 -B clock5r1.py "$PROFILE"
        python3 -B repeat_offsets.py "$PROFILE"
    else
        saved=results
        if [[ $PROFILE == bringup ]]; then saved=results/bringup; fi
        cp results/clock-cases.json "$saved"/clock-{repeated,offsets,summary}.json "$PROFILE/"
    fi
    python3 -B timing25.py "$PROFILE"
done
cd "$ROOT"
python3 -B -m verification.boards.signal.screen --replay "$tmp/sim"
