# SPDX-License-Identifier: Apache-2.0
"""Run isolated MAC and prior-storage trials without changing the ASIC build."""

import argparse
import os
import re
import sys
from pathlib import Path

import measure
import scale

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as pe


def synth(args, w, mode, prior=False):
    top = "prior_bank" if prior else "tile_mac"
    sources = f'"{HERE}/tile_mac.sv"'
    if prior:
        sources += f' "{HERE}/prior_bank.sv"'
    param = f"ROWS {mode}" if prior else f"MODE {mode}"
    design = f"read_verilog -sv {sources}\nchparam -set {param} {top}\nsynth -top {top} -noabc -flatten"
    data = pe.map_logic(w, args, design)
    # Normalize Yosys's escaped parameterized top and the signed dot bus
    # declaration for the gate-only Verilog subset supported by OpenSTA.
    p = w / "mapped.v"
    text = re.sub(
        r"^module \S+ \(", f"module {top} (", p.read_text(), count=1, flags=re.MULTILINE
    )
    p.write_text(
        re.sub(r"^(  (?:wire|output|input)) signed ", r"\1 ", text, flags=re.MULTILINE)
    )
    print(w.name, data["area"], flush=True)


def route(args, w, top):
    pe.disk_check(w)
    env = {"TOP": top, "BLOCK_STRICT": str(int(args.strict))}
    measure.checked(
        [
            "openroad",
            "-threads",
            str(args.threads),
            "-no_init",
            "-exit",
            HERE / "physical/route.tcl",
        ],
        w,
        w / "route.log",
        **env,
    )
    reports = [
        (w / f"{c}{rc}.rpt").read_text()
        for c in ("ss", "tt", "ff")
        for rc in ("", "-max", "-min")
    ]
    slacks = [
        min(float(re.search(rf"worst slack {sense} (.*)", r)[1]) for r in reports)
        for sense in ("max", "min")
    ]
    flags = max(r.count("(VIOLATED)") for r in reports)
    print(
        w.name,
        "worst setup/hold ns",
        *slacks,
        "most violation lines in one corner",
        flags,
        flush=True,
    )
    if (w / "drc.rpt").stat().st_size:
        print("Route DRC findings in", w / "drc.rpt", flush=True)


def run(args):
    args.root = args.root.resolve()
    args.pdk = (args.root / "artifacts/pdk-18519922/gf180mcuD").resolve()
    args.lib = args.pdk / "libs.ref" / measure.LIB
    args.alternate = False
    os.environ["PDK"] = str(args.pdk)
    args.out = args.out.resolve()
    args.out.mkdir(exist_ok=False, parents=True)
    vectors = args.inputs.resolve() if args.inputs else None
    exercise = measure.stress(args.out / "stress.txt")
    banks = set()
    for design in args.modes:
        mode = measure.DESIGNS.index(design)
        w = args.out / design
        w.mkdir()
        pe.disk_check(w)
        exe = measure.compile_sim(w, mode, args.pdk)
        scale.test(args.root, w, mode)
        measure.replay(w, exe, exercise, w)
        print(design, "RTL and 512 scaled updates passed", flush=True)
        if vectors:
            for folder in ("rtl", "more"):
                for source in sorted((vectors / folder).glob("*.txt")):
                    measure.replay(w, exe, source, args.out / "logs" / design)
        if not args.route:
            continue
        synth(args, w, mode)
        measure.compile_sim(w, mode, args.pdk, "mapped.v")
        route(args, w, "tile_mac")
        measure.power(
            args.root,
            w,
            mode,
            [exercise, w / "scale.txt"]
            + (sorted((vectors / "gate").glob("*.txt")) if vectors else []),
        )
        assert (w / "power/scale.csv").read_bytes() == (w / "scale.csv").read_bytes()
        rows = (1, 2, 2, 4, 4)[mode]
        bank = args.out / f"prior{rows}"
        if rows not in banks:
            bank.mkdir()
            synth(args, bank, rows, prior=True)
            route(args, bank, "prior_bank")
            banks.add(rows)
        scale.test(args.root, w, mode, bank)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--inputs", type=Path, help="directory from row_samples.py")
    p.add_argument(
        "--route", action="store_true", help="also map, route and replay gate activity"
    )
    p.add_argument(
        "--strict",
        action="store_true",
        help="apply derates, rebuild buffers and repair antennas",
    )
    p.add_argument("--threads", type=int, default=4)
    p.add_argument(
        "--modes", choices=measure.DESIGNS, nargs="+", default=measure.DESIGNS
    )
    opts = p.parse_args()
    if not __debug__ or opts.strict and not opts.route:
        p.error("Keep Python assertions enabled and use --strict only with --route")
    if opts.inputs and not any((opts.inputs / "rtl").glob("*.txt")):
        p.error("No workload panels found")
    run(opts)
