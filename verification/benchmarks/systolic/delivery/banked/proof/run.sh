#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root. Supply a staged banked tree and a fresh output path.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
src="${1:?Expected the source tree from stage.py banked --tree}/hardware/ip/accelerator"
out="${2:?Expected a new proof directory}"
mkdir "$out"
cp "$here"/bank2_v2.{sby,sv} "$out"
cp "$src"/core/{fp32_memory_controller,fp32_weight_unpack,fp32_block_scaler,fp32_epilogue,fp32_matmul_engine}.sv "$out"
cp "$src"/platform/{link_frontend,fp32_bank_arbiter,matmul_scratchpad,fp32_matmul_endpoint}.sv "$out"
if [[ -n "${BANKED:-}" ]]; then
    for input in "$out"/{fp32_*,link_frontend,matmul_scratchpad}.sv; do
        cmp "$input" "$BANKED/sources/$(basename "$input")"
    done
fi
cd "$out"
sby -j 2 bank2_v2.sby
