#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Read-only re-analysis of an existing block. PDK and TOP must match route.tcl.
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
case "$2" in /*) out=$2;; *) out=$PWD/$2;; esac
mkdir -p "$out"
cd "$1"
export BLOCK_STRICT=1
for rc in nom max min; do
    case "$rc" in nom) BLOCK_SPEF=routed.spef;; *) BLOCK_SPEF=routed-$rc.spef;; esac
    export BLOCK_SPEF
    for corner in ff tt ss; do
        CORNER=$corner sta -no_splash -no_init -exit "$dir/route_sta.tcl" > "$out/$corner-$rc.rpt" 2>&1
    done
done
