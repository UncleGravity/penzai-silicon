#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Stage one copy of the private P4 solver in a fresh directory.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$L"
mkdir -p study/results study/scripts timing capture/src
cp "$J"/study/scripts/{pass,layer}.py study/scripts/
cp "$J"/solver/{export,replay,census}.py .
cp "$here/timing.py" .
python3 -B "$P/power/serial/restore_serial.py" "$X"
tar -xzf "$P/routed.tar.gz" -C "$C/build/asic/shohin" candidate/chip_top.odb models
cp "$P/power/drivers/duty23.py" "$B/"
tar -xzf "$P/compute.tar.gz" -C "$X" esd/normal
mkdir -p "$S/data/normal/q8-step_meta-fp-mac"
(
    cd "$B"
    python3 -B bind.py q8-step_meta-fp-mac
    python3 -B -c 'import tick; tick.rc.stage("ft"); tick.rc.stage("st")'
)
(
    cd "$S"
    # The legacy launch driver always sources ./init.sh before invoking Python.
    # Preserve its setup and select the requested current capture in a wrapper.
    mv init.sh init-base.sh
    cp "$here/window.sh" init.sh
    . ./init.sh normal
    python3 -B -c 'import supply; supply.verify_models(); supply.calibration()'
)
# Re-run the stress harness on the current checkout and the selected powered
# netlist. Keep every generated simulation file outside the source tree.
src="$L/capture/src"
mkdir -p "$src"/{artifacts,hardware/targets,verification}
cp -R "$R/hardware/targets/gf180-asic" "$src/hardware/targets/"
cp -R "$R/hardware/ip" "$src/hardware/"
cp -R "$R/verification/"{reference,sim,silicon,electrical} "$src/verification/"
# The archived stimulus and pin checker still import the reference as model.
ln -s verification/reference "$src/model"
cp "$J/gates/fp32_power.py" "$src/verification/sim/"
ln -s "$PDK_ROOT" "$src/artifacts/pdk-18519922"
R="$src" bash "$D/thermal/replay.sh" "$@"
