#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From the repo root. Put all generated SBY inputs and witnesses in a new directory.
set -eu
p=verification/benchmarks/systolic/pipeline
ip=hardware/ip/accelerator
out=${1:?Pass a new output directory}
python3 "$p/stage.py" fast2 "$out"
cp "$p"/proof/*.{sby,sv} "$ip"/pipeline/{operand_fetch,scale_accumulate}.sv \
    "$ip/core/fp32_block_scaler.sv" verification/formal/fp32_bank_overlap.sv "$out"
# Use the real arbiter and the same host-ownership model as the production test.
sed -e 's@.*/fp32_bank_@fp32_bank_@' \
    -e '/-DPROVE_COMBINATIONAL/d' \
    -e 's/read_verilog -formal/read_verilog -DPIPELINE_DUAL_READ -formal/' \
    verification/formal/fp32_bank_overlap.sby > "$out/banks.sby"
cd "$out"
for unit in banks fetch scale; do
    sby -j 2 "$unit.sby"
done
