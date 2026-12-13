# SPDX-License-Identifier: Apache-2.0
"""Replay one routed tile controller against a set of matched panels."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = "gf180mcu_as_sc_mcu7t3v3"
DESIGNS = ("baseline", "alternate", "systolic", "wide", "mesh")


def checked(cmd, cwd, log, **env):
    with log.open("w") as f:
        status = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=f,
            stderr=subprocess.STDOUT,
            env={**os.environ, **env},
            check=False,
        )
    if (
        status.returncode
        or "Error:" in log.read_text()
        or (cmd[0] == "vvp" and "PASS" not in log.read_text())
    ):
        raise RuntimeError(f"{cmd[0]} failed, see {log}\n" + log.read_text()[-800:])


def guard(path):
    if shutil.disk_usage(path).free < 20 * 1024**3:
        raise RuntimeError("Less than 20 GiB free")


def compile_sim(w, mode, pdk, net=None):
    inputs = (
        [HERE / "tile_mac.sv"]
        if not net
        else ["-DMAPPED", w / net, pdk / "libs.ref" / LIB / "verilog" / f"{LIB}.v"]
    )
    name = Path(net).stem if net else "rtl"
    exe = w / (name + ".sim")
    checked(
        [
            "iverilog",
            "-g2012",
            "-s",
            "tb",
            f"-Ptb.MODE={mode}",
            "-o",
            exe,
            *inputs,
            HERE / "tb_tile.sv",
        ],
        w,
        w / (name + ".compile"),
    )
    checked(["vvp", exe], w, w / (name + ".test"))
    return exe


def replay(w, exe, source, logs, vcd=None):
    logs.mkdir(exist_ok=True, parents=True)
    dest = logs / (source.stem + ".csv")
    cmd = ["vvp", exe, f"+vectors={source}", f"+csv={dest}"]
    if vcd:
        cmd.append(f"+vcd={vcd}")
    checked(cmd, w, dest.with_suffix(".simlog"))
    return dest


def analyze(root, w, vcd, dest, prior=False):
    top, scope = (
        ("prior_bank", "tb/scoreboard/bank") if prior else ("tile_mac", "tb/dut")
    )
    inst = dest.with_suffix(".power")
    log = dest.with_suffix(".sta")
    checked(
        ["sta", "-no_init", "-no_splash", "-exit", HERE / "power.tcl"],
        w,
        log,
        GATES="routed.v",
        VCD=str(vcd),
        POWER=str(inst),
        ARRIVALS="1",
        TOP=top,
        SCOPE=scope,
    )
    text = log.read_text()
    assert re.search(r"unannotated\s+0\b", text)
    total = (
        float(
            next(
                line.split()[4]
                for line in text.splitlines()
                if line.startswith("Total ")
            )
        )
        * 1000
    )
    json_path = dest.with_suffix(".json")
    checked(
        [
            sys.executable,
            "-B",
            HERE / "peak.py",
            "--root",
            root,
            "--vcd",
            vcd,
            "--netlist",
            w / "routed.v",
            "--arrivals",
            log,
            "--power",
            inst,
            "--scope",
            scope,
            *([] if prior else ["--sram"]),
            "--out",
            json_path,
        ],
        w,
        dest.with_suffix(".report"),
    )
    stats = json.loads(json_path.read_text())
    if abs(total - stats["liberty_mw"]) > total * 1e-4 or stats["untimed_events"]:
        raise ValueError(f"Check activity accounting for {dest}")
    return stats


def stress(path):
    """Opposite signs across neighbors and alternation across K. Synthetic, not a bound."""
    with path.open("w") as f:
        for q4 in (0, 1):
            for swap in (0, 1):
                for j in range(32):

                    def pack(values):
                        return bytes(v & 255 for v in reversed(values)).hex()

                    a = pack([127 if (i ^ j) & 1 else -128 for i in range(4)])
                    pair = (-8, 7) if q4 else (-1, 1)
                    w = pack([pair[(c ^ (j if swap else 0)) & 1] for c in range(16)])
                    f.write(f"{q4} 4 {a} {w}\n")
    return path


def power(root, w, mode, stimuli):
    out = w / "power"
    out.mkdir(exist_ok=True)
    exe = compile_sim(w, mode, Path(os.environ["PDK"]), "routed.v")
    for source in stimuli:
        guard(w)
        with tempfile.TemporaryDirectory(dir=w) as scratch:
            vcd = Path(scratch) / "wave.vcd"
            dest = replay(w, exe, source, out, vcd)
            vcd.with_suffix(".csv").symlink_to(dest.resolve())
            stats = analyze(root, w, vcd, dest)
            print(
                w.name,
                source.stem,
                stats["cycles"],
                round(stats["energy_nj"], 2),
                round(stats["sram"]["bank1b3"]["worst_1ns_ma"], 2),
                flush=True,
            )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", choices=DESIGNS)
    parser.add_argument("layout", type=Path)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument(
        "--scale", type=Path, help="matching scale.txt from flow.py for this mode"
    )
    args = parser.parse_args()
    root = Path.cwd()
    os.environ["PDK"] = str(root / "artifacts/pdk-18519922/gf180mcuD")
    w = args.layout.resolve()
    if not (w / "routed.spef").is_file() or (w / "power").exists():
        parser.error("Expected a newly extracted layout without power results")
    traces = (
        sorted((args.inputs.resolve() / "gate").glob("*.txt")) if args.inputs else []
    )
    if args.scale:
        traces.append(args.scale.resolve())
    power(root, w, DESIGNS.index(args.design), [stress(w / "stress.txt"), *traces])
    if args.scale:
        assert (
            w / "power" / args.scale.with_suffix(".csv").name
        ).read_bytes() == args.scale.with_suffix(".csv").read_bytes()
