#!/bin/bash
set -eu
scripts="$(cd "$(dirname "$0")"; pwd)"
check="$(cd "$1"; pwd)"
shift
name=$1
shift
args=()
if [ "$name" != rtl ]; then
    args+=(--netlist "$(realpath "$1")")
    shift
fi
cd "$check/work"
for target in "$@"; do
    case "$target" in
        smoke) opt=() ;;
        startup) opt=(--startup) ;;
        2|4|8) opt=(--array "$target") ;;
        bridge) opt=(--bridge "$check/penzai") ;;
        bridge-slow) opt=(--bridge "$check/slow-penzai") ;;
        recovery) opt=(--bridge "$check/penzai" --bridge-recovery) ;;
        recovery-slow) opt=(--bridge "$check/slow-penzai" --bridge-recovery) ;;
        *) exit 1 ;;
    esac
    out="$check/$name-$target"
    echo "$(date) $out"
    python3 verification/sim/run_fp32_chip.py "${args[@]}" "${opt[@]}" --output "$out" >"$out.log" 2>&1
    grep '"status"' "$out/run.json"
    case "$target" in
        bridge) python3 "$scripts/accumulate.py" "$out" 2 ;;
        bridge-slow) python3 "$scripts/accumulate.py" "$out" 1 ;;
    esac
    # Keep logs, XML, metrics, and hashes. The Icarus executable alone can take gigabytes.
    if [ -f "$out/sim_build/sim.vvp" ]; then unlink "$out/sim_build/sim.vvp"; fi
done
