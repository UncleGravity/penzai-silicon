#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root with one fresh power directory per routed layout.
set -eu
: "${POWER_BUILD:?}" "${POWER_LAYOUT:?}" "${POWER_OUT:?}"
pdn="$PWD/verification/electrical/power"
power="$PWD/verification/benchmarks/systolic/paired/power"
export PYTHONPATH="$pdn:$power:$PWD/hardware/targets/gf180-asic/profile2-fp32"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
write=q8-step_b1-write-fp
cases=(q8-step "$write" q2_tile256_b0-read-mac q4_tile256_b0-read-mac)

current() {
    python3 "$pdn/branches.py" "$1" "$2"
    python3 "$pdn/rows.py" "$1" "$2"
}

geometry() {
    local name=$1
    shift
    python3 "$pdn/physical.py" "$@"
    cp "$POWER_OUT/physical.json" "$POWER_OUT/$name-geometry.json"
}

transient() {
    local name=$1 work=$2 dir="$POWER_OUT/calibration/runs/$1"
    shift 2
    python3 "$power/nonlinear.py" "$name" --case "$work" --bias source "$@"
    python3 "$power/sensitivity.py" "$name"
    python3 "$power/summarize.py" "$dir" > "$dir/review.csv"
    python3 "$power/currents.py" "$dir"
    current "$work" "em-$name-5ps"
}

case "${1:-}" in
capture)
    mkdir -p "$POWER_OUT"
    python3 "$pdn/models.py" --unpack
    python3 "$power/rx_loads.py"
    python3 -c 'import nonlinear; nonlinear.calibration()'
    python3 "$power/activity.py" q8-step
    python3 "$power/activity.py" q8-step --window b1-write-fp
    for q in q2 q4; do
        python3 "$power/activity.py" "$q"
        python3 "$power/activity.py" "$q" --window b0-read-mac
    done
    ;;
screen)
    python3 "$power/supply.py" init
    for work in "${cases[@]}"; do
        python3 "$power/supply.py" "$work" --scenarios stress short-low short-high --indices 2 0 1 3
        if [[ $work == q8* ]]; then
            python3 "$power/supply.py" "$work" --skew aligned --scenarios short-low short-high
        fi
        python3 "$power/supply.py" "$work" --scenarios short-high --currents
        current "$work" coupled-short-high-routed-2-5ps
    done
    geometry screen "${cases[@]}" --variants coupled-short-high-routed-2-5ps
    ;;
feedback)
    transient low q8-step --fixture short-low --step 8
    transient dense "$write" --fixture short-low --tracked --aligned --step 12
    transient high "$write" --fixture short-high --aligned --step 12
    geometry low q8-step --variants em-low-5ps
    geometry dense "$write" --variants em-dense-5ps em-high-5ps
    ;;
*) echo "Usage: bash power.sh capture|screen|feedback" >&2; exit 2 ;;
esac
