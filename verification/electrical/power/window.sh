# SPDX-License-Identifier: Apache-2.0
# Load the frozen solver's paths and models, using per-job current files.
. ./init-base.sh "$@"
if [ -n "${SCHED_FOLDER:-}" ]; then
    export POWER_OUT="$PWD/data/$SCHED_FOLDER"
    test -f "$POWER_OUT/complete.json"
fi
