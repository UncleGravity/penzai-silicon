#!/bin/sh
# From the checkout root inside the physical Nix shell. Each case gets a fresh directory.
set -eu
: "${POWER_BUILD:?Set POWER_BUILD to the selected build directory}"
layout="$POWER_BUILD/eco-final"
if test -d "$POWER_BUILD/candidate"; then layout="$POWER_BUILD/candidate"; fi
layout="${POWER_LAYOUT:-$layout}"
work="build/verification/tapeout-dec7/power/$(basename "$POWER_BUILD")/captures"
driver="verification/electrical/power/capture.py"
if test -n "${POWER_OUT:-}"; then
    work="$POWER_OUT/captures"
fi
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 OMP_NUM_THREADS=1
for rc in min nom max; do
    file="$layout/signoff/spef/$rc.spef"
    test -s "$file" || { echo "Missing power timing input $file" >&2; exit 1; }
done
mkdir -p "$work"
for case in "$@"; do
    set --
    case "$case" in
        q8-stress) mode=q8 ;;
        q8-step|q8-flip|q8-readback|q8-readback-high) mode="$case" ;;
        q1-stress) mode=q1 ;;
        q1-read-stress) mode=q1; set -- --first-cycle 429 ;;
        warm-reset) mode=warm-reset ;;
        *) echo "Unexpected capture $case" >&2; exit 2 ;;
    esac
    mkdir "$work/$case"
    rc=0
    python3 -u "$driver" --build "$POWER_BUILD" --layout "$layout" \
      --workload "$mode" --recorded-window-only --refine-zones --step-ps 5 \
      --core-current-scale 1.1 --out "$work/$case" "$@" > "$work/$case.log" 2>&1 || rc=$?
    echo "$case core-only status $rc"
    test -s "$work/$case/transient-ir-report.json" || { tail -25 "$work/$case.log"; exit 1; }
    echo "$rc" > "$work/$case.exit"
done
