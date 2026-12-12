"""Rebuild the final Lean power decks from a fresh powered capture and frozen driver calibration."""

import argparse
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

import numpy as np
import write_feedback
from core import BASE, LAYOUT, OUT, ROOT, digest, read, write
from readback import SOLVERS
from report import validated

INPUTS = ROOT / "artifacts/releases/lean-dec9/inputs/power-lean-cand3.tar.gz"
SHA256 = "a2337ddd41f65ec454d9d5534fe1b81bda36c9169a6dc1d051c0481732a650be"
CASES = ("routed-measured-guard", "routed-guard", "aligned-guard", "upper")


def restore(work):
    """The study includes executable analysis code. Verify it before import."""
    if not __debug__ or digest(INPUTS) != SHA256:
        raise ValueError("Enable assertions and restore the pinned Lean overlay")
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        with tarfile.open(INPUTS, "r:gz") as archive:
            for member in archive:
                if not member.isfile():
                    raise ValueError(member.name)
                archive.extract(member, tmp, filter="data")
        if not work.exists():
            Path(tmp).rename(work)
        else:
            for f in Path(tmp).rglob("*"):
                if f.is_file() and digest(f) != digest(work / f.relative_to(tmp)):
                    raise ValueError(f"Changed Lean input {f.relative_to(tmp)}")
    sys.path.insert(0, str(work))
    os.environ["WRITE_DRIVES"] = str(work / "drives")
    import write_drives

    info = read(work / "inputs.json")
    assert digest(Path(write_drives.__file__)) == info["driver_verifier"]
    assert write_drives.restore(work / "write-drives.tar.gz") == info["manifest"]
    assert info["netlist"] == digest(LAYOUT / "chip_top.pnl.v")
    assert info["layout"] == digest(LAYOUT / "chip_top.def")
    assert SOLVERS[digest(Path(shutil.which("ngspice")))] == "stock-47"
    cap = validated("q8-step")
    assert cap["window_selection"]["first_cycle_zero_based"] == 850
    assert cap["sram_commands"] == [[1, "write"]] * 5
    leaf = write_feedback.ir.power_edges._arrivals(
        (BASE / "q8-step/busy-edges.log").read_text()
    )[1]
    assert leaf == read(work / "drives/manifest.json")["sources"]["leaf_ns"]
    return info


def prepare(work, name):
    import closed

    high = name == "upper"
    aligned = name == "aligned-guard"
    launch = "fast-min" if high else "aligned" if aligned else "slow-min"
    write_feedback.prepare(
        work / "source" / name,
        "stress" if high else "low",
        launch,
        2,
        matched=aligned,
        profile="center" if high else "high",
        step=8,
        guard=0.5,
    )
    args = argparse.Namespace(
        name=name,
        source=name,
        dc=3.442 if high else 3.285,
        step=8.0,
        stop=200,
        metal="cu" if high else "au2",
        upstream="ideal" if high else "stress",
        trim=50.0 if high else 0.0,
        seed=None,
        seed_all=False,
        wave=None,
        report=False,
    )
    if name == "routed-measured-guard":
        # One measured switched-current increment per active byte. Keep idle exactly once.
        _, _, _, q = closed.original(name)
        z = np.load(work / "sram-wave.npz")
        assert np.allclose(q[:, 7:11], z["old_A"][:, None], atol=1e-14, rtol=0)
        q[:, 7:11] = z["new_A"][:, None]
        args.wave = name + ".npz"
        np.savez_compressed(
            work / args.wave,
            values=q,
            source=name,
            valid_ns=200,
            digest=digest(work / "sram-wave.npz"),
        )
    d = closed.prepare(args)
    if name == "routed-guard":
        # An initial DC estimate only. Both upstream capacitor branches are checked below.
        text = (d / "deck.cir").read_text()
        hint = ".nodeset v(upC201c)=3.285 v(upC201r)=3.285 v(upC202c)=3.285 v(upC202r)=3.285\n"
        (d / "deck.cir").write_text(text.replace(".options klu", hint + ".options klu"))
        p = read(d / "params.json")
        p["files"]["deck.cir"] = digest(d / "deck.cir")
        p["dc_hint"] = hint
        write(d / "params.json", p)


def check(d):
    import checkop
    import closed
    from linear import Replay

    result = closed.report(d)
    assert result["probes"] == len(closed.mesh["xy"])
    if d.name != "upper":
        op = checkop.check(d)
        write(d / "op.json", op)
        assert op and op["pass_dc"]
    rx = read(d / "receivers.json")
    assert len(rx) == 33 and sum(len(x["receiver_ns"]) for x in rx) == 170
    a = result["args"]
    w = Replay(d.name, step=1.25, stop=200, observed=d)
    rc = w.solve(metal=a["metal"], upstream=a["upstream"], trim=a["trim"])
    rc["error_mV"] = 1000 * max(
        abs(rc[k] - result["core"][k]) for k in ("min_V", "max_V")
    )
    write(d / "check.json", rc)
    assert rc["residual"] < 1e-7 and rc["error_mV"] < 0.35
    assert result["passes_current_check"] and result["passes_voltage_screen"]
    assert result["bus_ok"] and result["io_ok"]
    if d.name == "routed-measured-guard":
        sensitivities(w, d)
    elif d.name == "aligned-guard":
        # Separate the byte-current assumption from the simultaneous data launch.
        z = np.load(d.parents[1] / "sram-wave.npz")
        q = w.q.copy()
        assert np.allclose(q[:, 7:11], z["old_A"][:, None], atol=1e-14, rtol=0)
        q[:, 7:11] = z["new_A"][:, None]
        row = w.solve(q=q, metal="au2", upstream="stress", trim=0.0, dc=3.285)
        assert row["residual"] < 1e-7
        write(d / "fixed-current.json", {"measured-bytes": row})


def sensitivities(replay, d):
    """Keep the simulated pad currents fixed when testing the supply assumptions."""
    z = np.load(d.parents[1] / "sram-wave.npz")
    q = replay.q.copy()
    assert np.allclose(q[:, 7:11], z["new_A"][:, None], atol=1e-14, rtol=0)
    q[:, 7:11] = z["retained_fall_A"][:, None]
    rows = {}
    for name, conditions in (
        ("board", {"dc": 3.28533, "trim": 50.0}),
        ("board-warm", {"dc": 3.28533, "trim": 50.0, "period": 4}),
        ("guard-warm", {"dc": 3.285, "trim": 0.0, "period": 4}),
        ("guard-legacy-fall", {"dc": 3.285, "trim": 0.0, "q": q}),
    ):
        row = replay.solve(metal="au2", upstream="stress", **conditions)
        assert row["residual"] < 1e-7
        rows[name] = row
        print(name, row["min_V"], row["max_V"], flush=True)
    write(d / "fixed-current.json", rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Run ngspice, or recheck a completed run",
    )
    args = parser.parse_args()
    work = OUT / "lean"
    info = restore(work)
    d = work / "runs" / args.case
    if not d.exists():
        prepare(work, args.case)
    for key, sha in info["cases"][args.case].items():
        if digest(d / key) != sha:
            raise ValueError(f"Changed circuit input {d / key}")
    print("Matched the final nonlinear deck", args.case, flush=True)
    if args.simulate:
        import closed

        if not (d / "log").exists():
            closed.run(d)
        check(d)


if __name__ == "__main__":
    main()
