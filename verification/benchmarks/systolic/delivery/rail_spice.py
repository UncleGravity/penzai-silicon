# SPDX-License-Identifier: Apache-2.0
"""Replay passive mesh and current changes against the saved nonlinear pad circuits."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import rail_fixture
import split_supply
import supply
import write_grid
from check_wave import check_write, receiver_levels
from core import LAYOUT, MODELS, PDK, ROOT, digest, read, write
from guard import checked
from rails import READ, TRIALS, WRITE, change_mesh, demand, wave
from readback import raw_read


def solve(name, endpoint, root, review=False):
    import checkop

    sys.path.insert(0, str(ROOT / "verification/electrical/pads"))
    from receivers import inputs

    d = root / name / endpoint
    a = LAYOUT.parent / "power"
    isread = endpoint.startswith("r")
    lo = endpoint.endswith("lo")
    old = "3.4228" if lo else "3.4572"
    dc = 3.42877 if lo else 3.46323
    case, index = (READ, 0) if isread else (WRITE, 2)
    src = a / "calibration/runs" / ("trim-min" if lo else "trim-max")
    checked(src / "params.json")
    ref = read(src / "params.json")
    if isread:
        ident = "12-split-low" if lo else "10-split"
        src = a / f"return-q8-readback-ff-data-{ident}-index0"
    checked(src / "params.json")
    stored = read(src / "params.json")
    if name in ("both-lower", "control-lower", "fill4-lower"):
        assert endpoint == "rlo"
        dc = 3.41285
        trial = TRIALS["both-mapped" if name == "both-lower" else name.removesuffix("-lower")]
    else:
        trial = TRIALS[name]
    assert trial.board == trial.bond == 1
    assert digest(Path(shutil.which("ngspice"))) == ref["simulator_sha256"]
    assert stored["def_sha256"] == digest(LAYOUT / "chip_top.def")
    mesh, _, _ = supply.inputs(case)
    change_mesh(mesh, trial)
    q = demand(trial, case, index, 5, mesh)
    q[:, list(mesh["labels"]).index("logic")] = wave(case).ravel()
    q *= dc / 3.285
    if not review:
        d.mkdir(parents=True)
        meta = write_grid.prepare(d, mesh, q)
        assert meta["stop_ns"] == 200
        deck = (src / "deck.cir").read_text()
        if isread:
            assert digest(src / "deck.cir") == stored["deck_sha256"]
            assert f"Vsource buckavg 0 {old}\n" in deck and deck.count(old) == 2
            deck = deck.replace(old, str(dc))
            if lo:
                deck = deck.replace(".tran 12.0p 200n 0 12.0p", ".tran 10.0p 200n 0 10.0p")
        else:
            assert digest(src / "deck.cir") == ref["files"]["deck.cir"]
            shutil.copyfile(src / "ready.inc", d / "ready.inc")
            assert digest(d / "ready.inc") == ref["files"]["ready.inc"]
        assert f"Vsource buckavg 0 {dc}\n" in deck
        (d / "deck.cir").write_text(deck)
        shutil.copyfile(src / "inputs.inc", d / "inputs.inc")
        assert digest(d / "inputs.inc") == (
            stored["inputs_sha256"] if isread else ref["files"]["inputs.inc"]
        )
        pex = inputs(MODELS, dict.fromkeys(["1", "2", "44"], 0.025))
        for k, i in [("bi_24t", 6), ("in_s", 0)]:
            (d / (k + ".spice")).write_text(pex[i].replace("_probe", ""))
        for f in (PDK / "libs.tech/ngspice").glob("*.ngspice"):
            (d / f.name).symlink_to(f.resolve())
        for f, h in ref["files"].items():
            if f.endswith((".ngspice", ".spice")):
                assert digest(d / f) == h
        write(
            d / "params.json",
            {
                "params": {"stop": 200},
                "name": name,
                "endpoint": endpoint,
                "files": {p.name: digest(p) for p in d.iterdir()},
            },
        )
        print("Simulating", name, endpoint, flush=True)
        with (d / "log").open("w") as out:
            subprocess.run(
                ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
                cwd=d,
                stdout=out,
                stderr=subprocess.STDOUT,
                check=True,
            )
    params = read(d / "params.json")
    assert params["name"] == name and params["endpoint"] == endpoint
    assert all(digest(d / k) == h for k, h in params["files"].items())
    op = rail_fixture.check_dc(d, checkop.check(d), rail_fixture.SHORT)
    assert split_supply.check_both(d, op, rail_fixture.SHORT)["pass_dc"]
    t, v = raw_read(d)
    assert abs(t[-1] - 200) < 1e-4
    r = write_grid.recover(d, mesh, q, t, v, read(MODELS / "bonds.json")["pins"][10:16])
    assert r["passes_current_check"], r["residuals"]
    feed = np.array([v[f"pgv{i}"] - v[f"pgg{i}"] for i in range(3)])
    io = np.array([v[f"vp{i}"] - v[f"vn{i}"] for i in range(1, 73)])
    r.update(
        feed_V=[float(feed.min()), float(feed.max())],
        io_V=[float(io.min()), float(io.max())],
        trial=name,
        endpoint=endpoint,
    )
    r["raw_sha256"] = digest(d / "signals.raw")
    if isread:
        r["receiver_V"] = receiver_levels(t, v)
    else:
        r.update(check_write(src, mesh, q, dc, t, v, r["core"]))
    write(d / "result.json", r)
    print(name, endpoint, r["core"], r["feed_V"], r["io_V"])


if __name__ == "__main__":
    from guard import fixture

    p = argparse.ArgumentParser()
    p.add_argument("endpoint", choices=["wlo", "whi", "rlo", "rhi"])
    p.add_argument(
        "trial",
        choices=(
            "control",
            "fill4",
            "groups",
            "groups-fill",
            "groups-mapped",
            "both-mapped",
            "both-lower",
            "control-lower",
            "fill4-lower",
        ),
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--review", action="store_true")
    args = p.parse_args()
    with fixture():
        solve(args.trial, args.endpoint, args.out, args.review)
