# SPDX-License-Identifier: Apache-2.0
"""Map and verify isolated K32 dot-product rows. Optional gate-level trace replay."""

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent import futures
from pathlib import Path

BASE = Path(__file__).resolve().parent
LIB = "gf180mcu_as_sc_mcu7t3v3"
NAMES = [
    "booth",
    "serial",
    "canonical_serial",
    "ternary_only",
    "canonical_booth",
    "magnitude",
]


def command(args, **env):
    result = subprocess.run(
        args,
        check=False,
        env=dict(os.environ, **env),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.returncode or "Error:" in result.stdout:
        raise RuntimeError(str(args) + "\n" + result.stdout[-1800:])
    return result.stdout


def disk_check(path):
    if shutil.disk_usage(path).free < 20 * 1024**3:
        raise RuntimeError("Paused before next run with less than 20 GiB free")


def map_logic(w, args, design):
    disk_check(w)
    target = args.root / "hardware/targets/gf180-asic/profile2-fp32"
    cells = set(
        json.loads((target / "config.json").read_text())["EXTRA_EXCLUDED_CELLS"]
    )
    for kind in ["pnr", "synth"]:
        path = args.pdk / "libs.tech/librelane" / LIB / f"{kind}_exclude.cells"
        cells.update(path.read_text().split())
    exclude = " ".join(f"-dont_use {cell}" for cell in sorted(cells))
    lib = args.lib / f"lib/{LIB}__tt_025C_3v30.lib"
    (w / "abc.constr").write_text(f"set_driving_cell {LIB}__inv_2\nset_load 20.0\n")
    # Repeat with the production mapping recipe and the same buffer/sizing passes.
    strategy = ""
    if args.alternate:
        recipe = (target / "constraints/map.abc").read_text().strip()
        (w / "map.abc").write_text(
            recipe + "; buffer; upsize -D 40000; dnsize -D 40000; stime -p\n"
        )
        strategy = "-script map.abc"
    (w / "synth.ys").write_text(f"""{design}
dfflibmap -liberty {lib} {exclude}
abc -liberty {lib} {exclude} -constr abc.constr -D 40000 {strategy}
clean -purge
tee -o stat.json stat -json -liberty {lib}
write_verilog -noattr -noexpr -nodec mapped.v
""")
    subprocess.run(["yosys", "-ql", "synth.log", "synth.ys"], cwd=w, check=True)
    data = json.loads((w / "stat.json").read_text())["design"]
    mapped = data["num_cells_by_type"]
    if set(mapped) & cells or any(not c.startswith(LIB + "__") for c in mapped):
        raise ValueError(f"Unexpected cells in {w}")
    return data


def build(w, m, n, args):
    data = map_logic(
        w,
        args,
        f'''read_verilog -sv "{BASE}/shohin_pe.sv"
chparam -set METHOD {m} -set LANES {n} shohin_pe
synth -top shohin_pe -noabc -flatten''',
    )
    mapped = data["num_cells_by_type"]
    if mapped.get(LIB + "__dfxtp_2") != n * (14 if m == 3 else 21):
        raise ValueError("Unexpected accumulator flops, recheck power calibration")
    return data["area"]


def compile_tb(w, m, n, lib=None):
    exe = w / ("mapped.tb" if lib else "rtl.tb")
    sources = (
        ["-DMAPPED", w / "mapped.v", lib / "verilog" / f"{LIB}.v"]
        if lib
        else [BASE / "shohin_pe.sv"]
    )
    command(
        [
            "iverilog",
            "-g2012",
            "-s",
            "tb",
            f"-Ptb.LANES={n}",
            f"-Ptb.METHOD={m}",
            "-o",
            exe,
            *sources,
            BASE / "tb.sv",
        ]
    )
    log = command(["vvp", exe, *(["+exhaustive"] if n == 1 and not lib else [])])
    (exe.with_suffix(".test")).write_text(log)
    if "PASS" not in log:
        raise ValueError(log)
    return exe


def timing(w, lib, corner, vcd=None):
    env = {
        "OUT": str(w),
        "LIB": str(next((lib / "lib").glob("*__" + corner + "*.lib"))),
    }
    if vcd:
        env["VCD"] = str(vcd)
    text = command(["sta", "-no_splash", "-no_init", "-exit", BASE / "sta.tcl"], **env)
    if "VIOLATED" in text or "Warning:" in text:
        raise ValueError(text[:900])
    return text


def measure(w, m, n, exe, stim, lib):
    disk_check(w)
    with tempfile.TemporaryDirectory(dir=w) as scratch:
        vcd = Path(scratch) / "power.vcd"
        log = command(["vvp", exe, f"+stimulus={stim}", f"+vcd={vcd}"])
        t = timing(w, lib, "tt", vcd)
    (w / f"{stim.stem}.log").write_text(log + t)
    return energy(stim.stem, m, n, log + t)


def energy(workload, m, n, t):
    if not re.search(r"unannotated\s+0\b", t):
        raise ValueError(t[-1300:])
    nums = re.search(
        r"PASS products=(\d+) cycles=(\d+) toggles=(\d+) ones=(\d+) final=(\d+)", t
    )
    products, cycles, toggles, ones, last = map(int, nums.groups())
    fields = next(line.split() for line in t.splitlines() if line.startswith("Total "))
    internal, switch, leakage, total = map(float, fields[1:5])
    if total <= 0 or abs(internal + switch + leakage - total) > 1e-5 * total:
        raise ValueError(f"Unexpected OpenSTA power breakdown: {fields}")
    mw = total * 1000
    # This library has no internal energy for dfxtp_2. Use cell VDD only.
    seq = float(re.search(r"^Sequential\s+(\S+)", t, re.MULTILINE)[1])
    if seq != 0 or (toggles + last) % 2:
        raise ValueError("Check register energy model")
    bits = n * (14 if m == 3 else 21)
    rise = (toggles + last) // 2
    fall = toggles - rise
    ff_pj = (
        (cycles * bits - ones - fall) * 237.4386
        + rise * 534.8277
        + (ones - rise) * 239.7955
        + fall * 605.1243
    ) / 1000
    pj = mw * 40 * cycles + ff_pj
    return {
        "workload": workload,
        "products": products * n,
        "cycles": cycles,
        "q_toggles": toggles,
        "liberty_mw": round(mw, 6),
        "ff_mw": round(ff_pj / (40 * cycles), 6),
        "total_mw": round(pj / (cycles * 40), 6),
        "pj_mac": round(pj / (products * n), 5),
    }


def evaluate(args, m, n):
    label = {"method": NAMES[m], "lanes": n}
    w = args.out / f"{NAMES[m]}-{n}"
    w.mkdir()
    compile_tb(w, m, n)
    if args.rtl_only:
        print("PASS RTL", m, n, flush=True)
        return None, []
    area = build(w, m, n, args)
    row = dict(**label, area_um2=area)
    for corner in ["ss", "tt", "ff"]:
        s = timing(w, args.lib, corner)
        (w / f"{corner}.log").write_text(s)
        for check, kind in [("setup", "max"), ("hold", "min")]:
            slack = float(re.search(f"worst slack {kind} (.*)", s)[1])
            if slack < 0:
                raise ValueError(f"{w}: {corner} {check} failed")
            row[f"{corner}_{check}_ns"] = slack
    exe = compile_tb(w, m, n, args.lib)
    print("PASS RTL, mapped gates and STA", NAMES[m], n, area, flush=True)
    power = []
    if n == args.trace_lanes:
        for stim in args.stimuli:
            if m == 3 and not stim.name.startswith("bonsai"):
                continue
            r = measure(w, m, n, exe, stim, args.lib)
            power.append({**label, **r})
            print(NAMES[m], stim.stem, r["cycles"], r["pj_mac"], flush=True)
    return row, power


def save(path, rows):
    if rows:
        with path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--pdk", type=Path, help="path to gf180mcuD")
    p.add_argument("--out", type=Path, required=True, help="new build directory")
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--rtl-only", action="store_true")
    p.add_argument(
        "--alternate",
        action="store_true",
        help="check robustness to ABC mapping recipe",
    )
    p.add_argument(
        "--stimuli", type=Path, help="optional signed vectors from stimuli.py"
    )
    p.add_argument("--trace-lanes", type=int, choices=(8, 16), default=16)
    args = p.parse_args()
    args.root = args.root.resolve()
    args.pdk = (args.pdk or args.root / "artifacts/pdk-18519922/gf180mcuD").resolve()
    args.lib = args.pdk / "libs.ref" / LIB
    if args.stimuli:
        files = sorted(args.stimuli.glob("*.txt"))
        args.stimuli = [
            f
            for f in files
            if f.stem in ("conv_int4", "ffn_int4", "bonsai1", "bonsai8", "bonsai16")
        ]
        if args.rtl_only or not args.stimuli:
            p.error("Trace replay needs a mapped run and at least one workload")
        for f in args.stimuli:
            if any(
                len(line.split()[-1]) != 2 * args.trace_lanes
                for line in f.read_text().splitlines()
            ):
                p.error(f"Unexpected width for {f}")
    else:
        args.stimuli = []
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    with futures.ThreadPoolExecutor(args.jobs) as pool:
        tasks = [
            pool.submit(evaluate, args, m, n)
            for n in (16, 8, 1)
            for m in range(len(NAMES))
        ]
        rows = [task.result() for task in tasks]
    save(args.out / "timing.csv", [r for r, power in rows if r])
    save(args.out / "energy.csv", [p for r, power in rows for p in power])


if __name__ == "__main__":
    main()
