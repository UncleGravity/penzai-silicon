# SPDX-License-Identifier: Apache-2.0
"""Screen grant timing on the powered guard layout, excluding any new logic area."""

import argparse
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import activity
from core import BASE, LAYOUT, ROOT, digest, read, write

HERE = Path(__file__).resolve().parent
GATES = "863706bdc5abd275d5c17258ef54ad1597b9df17104fabca056129feff57a3a3"
MASK = {
    "control": "1'b0",
    "serial": "1'b1",
    "quiet": "snapshot_pending || fp_busy",
    # _00608_ drives pending.D on this netlist. With pending clear during
    # normal computation, this is the last MAC of the group. An accepted
    # grant reaches the SRAM one cycle later.
    "early": "snapshot_pending || fp_busy || chip._00608_",
    "meta": "fp_busy && fetching",
}


def capture(mode):
    assert digest(LAYOUT / "chip_top.pnl.v") == GATES
    dest = BASE / f"q8-step_{mode}"
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        top = Path(temp)
        for project in ("model", "hardware", "artifacts", "spec"):
            if (ROOT / project).is_dir():
                (top / project).symlink_to(ROOT / project)
        bench = top / "verification/sim"
        bench.mkdir(parents=True)
        for f in (ROOT / "verification/sim").iterdir():
            target = bench / f.name
            if f.name == "run_fp32_chip.py":
                shutil.copyfile(f, target)
            elif f.name == "matmul_chip_tb.sv":
                probe = (HERE / "grant_tb.sv").read_text().replace("POLICY_EXPR", MASK[mode])
                anchor = "    reg capture = 1'b0;"
                assert f.read_text().count(anchor) == 1
                target.write_text(f.read_text().replace(anchor, anchor + "\n" + probe))
            elif f.name == "fp32_power.py":
                # At full serialization, writing the last word implies compute finished.
                data = f.read_text()
                if mode == "serial":
                    check = 'assert after["busy"] and after["active_wbank"] == bank'
                    assert data.count(check) == 1
                    data = data.replace(check, 'assert not after["busy"]')
                target.write_text(data)
            else:
                target.symlink_to(f)
        with patch.object(activity.act, "ROOT", top):
            activity.act.capture(Path(os.environ["POWER_BUILD"]), LAYOUT, dest, workload="q8-step")
    meta = read(dest / "activity.json")
    meta.update(
        write_policy=mode,
        write_inhibit=MASK[mode],
        schedule_tb_sha256=digest(HERE / "grant_tb.sv"),
    )
    write(dest / "activity.json", meta)
    summary = activity.census(dest)
    assert summary["operations"]["b1-write"] == 1024
    if mode == "control":
        check()
    print(mode, summary["cycles"], summary["operations"])


def events(src):
    data = src.read_bytes().split(b"$version\n", 1)[1]
    header, initial = data.split(b"#0\n$dumpvars\n", 1)
    yield header
    init, changes = initial.split(b"\n$end\n", 1)
    yield sorted(init.splitlines())
    for group in changes.removeprefix(b"#").split(b"\n#"):
        stamp, _, updates = group.partition(b"\n")
        # Icarus can emit unrelated simultaneous changes in a different order.
        yield int(stamp), sorted(updates.splitlines())


def check():
    guard, control = BASE / "q8-step", BASE / "q8-step_control"
    assert read(guard / "census.json") == read(control / "census.json")
    original = events(guard / "busy.vcd")
    masked = events(control / "busy.vcd")
    for index, (a, b) in enumerate(zip(original, masked, strict=True)):
        if a != b:
            raise ValueError(f"Control diverges at VCD group {index}")
    print(f"Control matches over {index - 1} timestamps.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MASK)
    if not __debug__:
        parser.error("Enable assertions")
    capture(parser.parse_args().mode)
