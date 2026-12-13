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

pipeline=false
paired=false
guard=false
dense=$write
pair=q8-step_both-read-fp
case ${2:-} in
    --pipeline) pipeline=true; paired=true ;;
    --single) pipeline=true ;;
    --guard) pipeline=true; guard=true ;;
    "") ;;
    *) echo "Expected --pipeline, --single, --guard or no additional flag" >&2; exit 2 ;;
esac
if "$pipeline"; then
    # Measure consecutive host writes separately from writes with scaling.
    dense=q8-step_b1-write-mac
    cases+=("$dense" q2_tile256 q4_tile256)
fi
if "$paired"; then
    cases+=("$pair" q2_tile256_both-read-fp q4_tile256_both-read-fp)
fi

capture_window() {
    if "$paired"; then set -- "$@" --dual-reads; fi
    python3 "$power/activity.py" "$@"
}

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
    if [[ $name == cycle-* || $name == trim-* ]]; then
        python3 "$power/../../pipeline/cycle_spice.py" "$name"
    elif [[ $name == split-* ]]; then
        python3 "$power/split_supply.py" "$name" "$work" "$@"
    else
        python3 "$power/nonlinear.py" "$name" --case "$work" --bias source "$@"
    fi
    # Only replay a period when the pad sequence and core loads wrap.
    if [[ $work = q8-step || $work = "$dense" ]]; then
        python3 "$power/sensitivity.py" "$name"
    fi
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
    capture_window q8-step
    capture_window q8-step --window b1-write-fp
    if "$pipeline"; then capture_window q8-step --window b1-write-mac; fi
    if "$paired"; then capture_window q8-step --window both-read-fp; fi
    for q in q2 q4; do
        capture_window "$q"
        capture_window "$q" --window b0-read-mac
        if "$paired"; then capture_window "$q" --window both-read-fp; fi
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
    transient dense "$dense" --fixture short-low --tracked --aligned --step 12
    transient high "$dense" --fixture short-high --aligned --step 12
    geometry low q8-step --variants em-low-5ps
    geometry dense "$dense" --variants em-dense-5ps em-high-5ps
    if "$paired"; then
        transient overlap "$write" --fixture short-low --tracked --aligned --step 12
        transient pair "$pair" --fixture short-low --tracked --aligned --step 12 --index 0
        geometry overlap "$write" --variants em-overlap-5ps
        geometry pair "$pair" --variants em-pair-5ps
    fi
    ;;
split)
    "$pipeline" || { echo "Select --single, --guard or --pipeline for the split supply" >&2; exit 2; }
    python3 "$power/split_screen.py" "${cases[@]}" --indices 2 0 1 3
    python3 "$power/split_screen.py" q8-step "$dense" "$write" --skew aligned
    if "$guard"; then
        for name in cycle-min cycle-max trim-min trim-max; do
            transient "$name" "$write"
            geometry "$name" "$write" --variants "em-$name-5ps"
        done
        exit 0
    fi
    if ! "$paired"; then
        transient split-low "$write" 3.4228 3.2835 --aligned
        transient split-high "$write" 3.4572 3.3165 --upper --aligned
        # --upper selects the copper fixture and faster driver timing.
        transient split-max "$write" 3.4572 3.3165 --upper --index 0
        transient split-min "$write" 3.4228 3.3165 --upper --aligned
        transient cycle-min "$write"
        transient cycle-max "$write"
        for name in split-low split-high split-max split-min cycle-min cycle-max; do
            geometry "$name" "$write" --variants "em-$name-5ps"
        done
        exit 0
    fi
    python3 "$power/split_screen.py" "$pair" --skew aligned
    transient split-pair "$pair" 3.4228 3.2835 --index 0
    transient split-high "$write" 3.4572 3.3165 --upper --aligned
    transient split-q2 q2_tile256_both-read-fp 3.4572 3.3165 --upper --index 0
    geometry split-pair "$pair" --variants em-split-pair-5ps
    geometry split-high "$write" --variants em-split-high-5ps
    geometry split-q2 q2_tile256_both-read-fp --variants em-split-q2-5ps
    ;;
*) echo "Usage: bash power.sh capture|screen|feedback|split [--pipeline|--single|--guard]" >&2; exit 2 ;;
esac
