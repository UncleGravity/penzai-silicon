#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Focused comparison on engineering streamouts before dummy fill and seal ring.
set -eu
runset=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["KLAYOUT_DRC_RUNSET"])' "$1/resolved-config.json")
klayout -b -r "$runset" -rd input="$2" -rd report="$3.lyrdb" -rd topcell=chip_top -rd variant=gf180mcuD \
 -rd decks=comp,contact,metal1,poly2,via1,density -rd threads=2 -rd workers=1 > "$3.log" 2>&1
