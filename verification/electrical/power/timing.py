# SPDX-License-Identifier: Apache-2.0
"""Bind the restored Liberty inputs and re-extract routed clock arrivals once."""

import os
from pathlib import Path

from core import BASE, BUILD, LAYOUT, ROOT, ir, read, write


def library(name):
    old = Path(name)
    if "gf180mcuD" in old.parts:
        root = "gf180mcuD"
        base = Path(os.environ["PDK_ROOT"])
    elif "hardware" in old.parts:
        root = "hardware"
        base = ROOT
    else:
        root = "models"
        base = BUILD
    return str(base.joinpath(*old.parts[old.parts.index(root):]).resolve(strict=True))


config = BUILD / "resolved-config.json"
cfg = read(config)
for libs in (cfg["CELL_LIBS"], cfg["PAD_LIBS"], *(m.get("lib", {}) for m in cfg["MACROS"].values())):
    for paths in libs.values():
        paths[:] = [library(p) for p in paths]
write(config, cfg)

out = Path.cwd() / "timing"
timing = ir.power_timing.measure(LAYOUT, out, cfg)
if timing != read(BASE / "q8-step/transient-ir-report.json")["timing"]:
    raise ValueError("Routed clock arrivals changed")
write(out / "clock-timing.json", timing)
