# SPDX-License-Identifier: Apache-2.0
"""Replay a matched or independently ranked grant-policy window on guard."""

import argparse
import csv
import os
import sys
from pathlib import Path
from unittest.mock import patch

import activity
import core
import numpy as np
from core import BASE, LAYOUT, OUT, digest, ir, read, write
from cycle_power import compare, separate, supply
from fp_stagger import moved
from network import loads

act = activity.act


def extract(mode, window):
    tag = "q8-step" if mode == "guard" else f"q8-step_{mode}"
    name = f"{tag}_{window}"
    dest = BASE / name
    src = BASE / tag
    supply.verify_models()
    meta = read(src / "activity.json")
    assert meta["status"] == "PASS" and meta["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert meta["vcd_sha256"] == digest(src / "busy.vcd")
    assert meta["workload"] == "q8-step" and not meta["forced_gate_pins"]
    assert meta.get("write_policy", "guard") == mode
    pick = read(src / "census.json")["search"].get(window)
    if window == "peak":
        first = meta["high_activity"]["first_cycle_zero_based"]
    elif window == "fixed":
        first = read(BASE / "q8-step/census.json")["search"]["b1-write-fp"]["first"]
    else:
        assert pick and pick["best_overlap"]
        first = pick["first"]
    if (OUT / name / "inputs.json").exists():
        saved = read(dest / "activity.json")
        assert saved["vcd_sha256"] == meta["vcd_sha256"]
        assert saved["high_activity"]["first_cycle_zero_based"] == first
        return name
    dest.mkdir(parents=True, exist_ok=True)
    trace = (src / "busy.vcd").read_bytes()
    meta["high_activity"] = act.high_activity(
        trace, dest, meta["duration_ps"] // act.PERIOD_PS, first
    )
    del trace
    meta["sram_commands"] = list(map(list, act.sram_commands(dest / "high-activity.vcd")))
    if pick:
        assert meta["sram_commands"] == pick["commands"]
    print(name, first, meta["sram_commands"], flush=True)
    write(dest / "activity.json", meta)
    if not (dest / "busy.vcd").exists():
        (dest / "busy.vcd").symlink_to(src / "busy.vcd")
    assert digest(dest / "busy.vcd") == meta["vcd_sha256"]
    args = [
        "window",
        "--build",
        os.environ["POWER_BUILD"],
        "--layout",
        str(LAYOUT),
        "--recorded-window-only",
        "--workload",
        "q8-step",
        "--refine-zones",
        "--step-ps",
        "5",
        "--core-current-scale",
        "1.1",
        "--out",
        str(dest),
    ]
    with (
        patch.object(act, "capture", lambda *_, **kw: dest / "busy.vcd"),
        patch.object(sys, "argv", args),
    ):
        try:
            ir.main()
        except SystemExit as exc:
            if str(exc) != "Rev 3 power screen fell below 3.0 V":
                raise
    core.prepare(name, OUT / name)
    return name


def idle_writes(case, index, step, mesh):
    """Remove only the extra write current. This is an attribution test."""
    assert case == "q8-step_b1-write-fp" and step == 5
    report = read(BASE / case / "transient-ir-report.json")
    corner = report["transient_cases"][index]
    q = loads(case, index, step, mesh)
    args = (
        report["timing"],
        corner["profile"],
        corner["skew_bound"],
        np.arange(8000) * 0.005,
    )
    cmd = report["sram_commands"]
    assert cmd.count([1, "write"]) == 4
    np.testing.assert_allclose(q[:, 3:19], ir.recorded_currents(cmd, *args), atol=1e-14, rtol=0)
    idle = [[None, "idle"] if c == [1, "write"] else c for c in cmd]
    q[:, 3:19] = ir.recorded_currents(idle, *args)
    return q


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["guard", "quiet", "early", "meta", "serial"])
    p.add_argument("window")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--grid",
        action="store_true",
        help="Test 64 package, source and launch combinations",
    )
    group = p.add_mutually_exclusive_group()
    group.add_argument("--idle-writes", action="store_true")
    group.add_argument("--shift-ps", type=int, choices=[0, -250, -350], default=0)
    args = p.parse_args()
    if not __debug__:
        p.error("Enable assertions")
    name = extract(args.mode, args.window)
    supply.verify_models()
    supply.calibration()
    args.out.mkdir(parents=True, exist_ok=True)
    change = idle_writes if args.idle_writes else moved(args.shift_ps)
    with (
        patch.object(supply, "loads", change),
        separate(),
        (args.out / (name + ".csv")).open("x") as f,
    ):
        writer = None
        for row in compare(name, 3.446, args.out, 0.005, args.grid):
            row["shift_ps"] = args.shift_ps
            row["idle_writes"] = args.idle_writes
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            f.flush()


if __name__ == "__main__":
    main()
