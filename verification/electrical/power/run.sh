#!/bin/sh
# One independent evidence directory per routed layout. Run from the checkout root.
set -eu
echo "Single-supply simulation fixture only. Use screen.py for the split-rail record." >&2
: "${POWER_BUILD:?Set POWER_BUILD to the routed build directory}"
: "${POWER_OUT:=build/verification/electrical/power/$(basename "$POWER_BUILD")}"
export POWER_BUILD POWER_OUT
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 OMP_NUM_THREADS=1
a=verification/electrical/power
# Refuse a full run over a prior gate capture. Individual stages can be repeated
# deliberately when their inputs are unchanged.
stage=${1:-all}
case "$stage" in
    all|capture) if test -e "$POWER_OUT/captures"; then
        echo "Existing captures in $POWER_OUT. Select a new POWER_OUT or resume a later stage." >&2
        exit 2
    fi ;;
    prepare|simulate|em|report|readback|upper) ;;
    *) echo "Usage: sh $a/run.sh [all|prepare|capture|simulate|em|report|readback|upper]" >&2; exit 2 ;;
esac
mkdir -p "$POWER_OUT"
python3 "$a/models.py" --unpack
if test "$stage" = upper; then
    test -s "$POWER_OUT/q8-step/inputs.json"
    python3 "$a/pads.py" --upper
    python3 "$a/replay.py" q8-step upper-center 0 2 1 3 --profile center --upper
    python3 "$a/replay.py" q8-step upper 0 2 1 3 --upper
    python3 "$a/replay.py" q8-step upper-periodic 0 --profile center --upper --precycles 2
    python3 "$a/replay.py" q8-step upper-10ps 0 --profile center --upper --step 10
    python3 "$a/replay.py" q8-step upper-scaled 0 --profile center --upper --core-scale 1.04303
    for step in 2.5 1.25; do
        python3 "$a/replay.py" q8-step "upper-${step}ps" 0 --profile center --upper --step "$step"
    done
    python3 "$a/replay.py" q8-step upper-scaled-fine 0 --profile center --upper --step 2.5 --core-scale 1.04303
    python3 "$a/replay.py" q8-step lower-center-fine 2 --profile center --step 2.5
    python3 "$a/replay.py" q8-step lower-fine 2 --step 2.5
fi
if test "$stage" = readback; then
    : "${2:?Run readback with a completed routed 30-wire PEX directory}"
    c=${3:-q8-readback}
    case "$c" in
        q8-readback|q8-readback-high) ;;
        *) echo "Invalid readback workload $c" >&2; exit 2 ;;
    esac
    if ! test -d "$POWER_OUT/captures/$c"; then sh "$a/capture.sh" "$c"; fi
    if ! test -s "$POWER_OUT/$c/inputs.json"; then python3 "$a/core.py" "$c"; fi
    python3 "$a/readback.py" "$2" --case "$c"
fi
if test "$stage" = all || test "$stage" = prepare; then
    python3 "$a/test_power.py"
    python3 "$a/pads.py"
    python3 "$a/ready.py"
fi
if test "$stage" = all || test "$stage" = capture; then
    sh "$a/capture.sh" q8-stress q1-stress q1-read-stress warm-reset q8-flip q8-step
fi
if test "$stage" = all || test "$stage" = simulate; then
    for c in q8-stress q1-stress q1-read-stress q8-flip q8-step; do
        python3 "$a/core.py" "$c"
        python3 "$a/replay.py" "$c" measured 0 2 1 3
        if test "$c" = q8-stress || test "$c" = q8-step; then
            python3 "$a/replay.py" "$c" r300 0 2 --bond-ohm 0.300
            n=5
            if test "$c" = q8-step; then n=2; fi
            python3 "$a/replay.py" "$c" periodic 0 2 --precycles "$n"
        fi
        if test "$c" = q8-step; then
            python3 "$a/replay.py" "$c" center 0 2 --profile center
        fi
        if test "$c" = q8-stress || test "$c" = q1-stress; then
            python3 "$a/replay.py" "$c" control 0 2 --mode baseline
            python3 "$a/replay.py" "$c" quiet 0 2 --mode quiet
            python3 "$a/replay.py" "$c" half 0 2 --step 10
            python3 "$a/replay.py" "$c" center 0 2 --profile center
            python3 "$a/replay.py" "$c" late 0 2 --shift 4
        fi
    done
fi
if test "$stage" = all || test "$stage" = em; then
    for c in q8-stress q1-stress q8-step; do
        python3 "$a/dc.py" "$c"
        python3 "$a/branches.py" "$c" measured-2 measured-0 dc100
        python3 "$a/rows.py" "$c" measured-2 measured-0 dc100
    done
    python3 "$a/physical.py" q8-stress q1-stress q8-step
fi
if test "$stage" = all || test "$stage" = report; then
    python3 "$a/report.py" --mixed --warm --sweep --flip --wire
    echo "Review $POWER_OUT/summary.json"
fi
