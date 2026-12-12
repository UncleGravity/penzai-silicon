"""Extract the Rev 3 return pad from chip GDS, verify it and screen output slew.

Run with KLayout's Python module, Magic, Netgen and ngspice on PATH. The
isolated pad uses ideal rails and lumped loads. The board replay consumes
norm-pex.spice and the matching flat-results.json receipt. Only the affected
Magic deck gets a private copy with corrected DSS rule order. Use --stock-magic
to reproduce the original behavior with all extraction checks still enabled.
"""
import argparse
import itertools
import json
import math
import os
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from magic_pad import prepare_magic
from signoff import DEFAULT_BUILD, ROOT

CELL = "gf180mcu_ocd_io__bi_24t"
PORTS = "A CS DVDD DVSS IE OE PAD PD PU SL VDD VSS Y"
INPUT_PORTS = "DVDD DVSS PAD PD PU Y VDD VSS"
PADS = {CELL: PORTS, "gf180mcu_ocd_io__in_c": INPUT_PORTS, "gf180mcu_ocd_io__in_s": INPUT_PORTS}
PDK_ROOT = Path(os.environ.get("PDK_ROOT", ROOT / "artifacts/pdk-18519922"))
PVT = {"ff": (3.63, -40), "typical": (3.3, 25), "ss": (2.97, 125)}


def digest(path):
    with path.open("rb") as f:
        h = sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def run(work, log, cmd, **kwargs):
    with (work / log).open("w") as f:
        subprocess.run(cmd, cwd=work, text=True, stdout=f, stderr=subprocess.STDOUT, check=True, **kwargs)
    return (work / log).read_text(errors="replace")


def normalize(src, dst, cell=CELL):
    """Orient mirrored DSS fingers with PAD as drain, preserving diffusion geometry."""
    rows = []
    fingers = Counter()
    for row in src.read_text().splitlines():
        if "_06v0_dss " in row:
            cols = row.split()
            fingers[cols[5]] += 1
            if (cols[1] == "PAD") == (cols[3] == "PAD"):
                raise ValueError(f"Unexpected output transistor: {row}")
            if cols[3] == "PAD":
                cols[1], cols[3] = cols[3], cols[1]
                params = dict(pair.split("=") for pair in cols[6:])
                for a, b in (("d_sab", "s_sab"), ("ad", "as"), ("pd", "ps"), ("nrd", "nrs")):
                    if a in params or b in params:
                        params[a], params[b] = params[b], params[a]
                row = " ".join(cols[:6] + [f"{k}={v}" for k, v in params.items()])
        rows.append(row)
    if rows.count(f".subckt {cell} {PADS[cell]}") != 1:
        raise ValueError(f"Unexpected pad or pin order in {src}")
    if fingers != {"nfet_06v0_dss": 8, "pfet_06v0_dss": 12}:
        raise ValueError(f"Incomplete 6 V DSS extraction in {src}: "
                         f"expected 8 nFET and 12 pFET fingers, got {dict(fingers)}")
    dst.write_text("\n".join(rows) + "\n")


def extract(gds, pdk, work, *, pad_name=CELL, stock=False):
    import klayout.db as k

    chip = k.Layout()
    chip.read(str(gds))
    pad = chip.cell(pad_name)
    if pad is None or not any(inst.cell == pad for inst in chip.top_cell().each_inst()):
        raise ValueError(f"No {pad_name} instance in {gds}")
    options = k.SaveLayoutOptions()
    options.select_cell(pad.cell_index())
    chip.write(str(work / "bi.gds"), options)
    # Retain only the pad's own labels. Internal labels can alias after flattening.
    layout = k.Layout()
    layout.read(str(work / "bi.gds"))
    top = layout.top_cell()
    for cell in layout.each_cell():
        if cell != top:
            for layer in layout.layer_indexes():
                for shape in list(cell.shapes(layer).each(k.Shapes.STexts)):
                    shape.delete()
    top.flatten(True)
    layout.write(str(work / "full.gds"))
    tcl = f"""drc off
crashbackups stop
gds read full.gds
load {pad_name}
select top cell
expand
set i 0
foreach name {{{PADS[pad_name]}}} {{
    incr i
    if {{[port $name exists]}} {{port $name index $i}} else {{port $name make $i}}
}}
extract unique notopports
extract all
feedback save feedback.txt
ext2spice lvs
ext2spice short voltage
ext2spice -o full-lvs.spice
ext2spice cthresh 0
ext2spice extresist off
ext2spice merge none
ext2spice -o full-pex.spice
quit -noprompt
"""
    view, deck = prepare_magic(pdk, work, stock=stock)
    (work / "magic-deck.json").write_text(json.dumps(deck, indent=2) + "\n")
    magic = run(work, "magic.log", ["magic", "-dnull", "-noconsole", "-rcfile",
                view / "libs.tech/magic/gf180mcuD.magicrc"], input=tcl,
                env={**os.environ, "PDK_ROOT": str(view.parent)})
    if (re.search(r"[1-9]\d* errors?|no such node|invalid command name", magic, re.IGNORECASE)
            or "Illegal overlap" in (work / "feedback.txt").read_text()):
        raise ValueError(f"Check extraction diagnostics in {work}/magic.log")
    for kind in ("lvs", "pex"):
        normalize(work / f"full-{kind}.spice", work / f"norm-{kind}.spice", pad_name)
    pex = (work / "norm-pex.spice").read_text().splitlines()
    devices = [line for line in pex if not line.startswith("C")]
    if devices == pex or devices != (work / "norm-lvs.spice").read_text().splitlines():
        raise ValueError("Expected the LVS netlist with extracted capacitances added")
    reference = pdk / "libs.ref/gf180mcu_ocd_io/spice/gf180mcu_ocd_io.spice"
    run(work, "netgen.log", ["netgen", "-batch", "lvs", f"norm-lvs.spice {pad_name}",
        f"{reference} {pad_name}", pdk / "libs.tech/netgen/gf180mcuD_setup.tcl", "norm-lvs.out"])
    report = (work / "norm-lvs.out").read_text()
    if "Final result: Circuits match uniquely." not in report or "property errors" in report.lower():
        raise ValueError(f"Pad LVS failed, see {work}/norm-lvs.out")
    return reference


def simulate(work, case):
    model, temp, load, step, fall_only = case
    vdd = PVT[model][0]
    name = f"{'fallonly' if fall_only else 'norm'}{temp}-{model}-{load}-{step}"
    stimulus = f"0 {vdd} 4n {vdd} 4.25n 0 23n 0" if fall_only else (
        f"0 0 4n 0 4.25n {vdd} 24n {vdd} 24.25n 0 44n 0")
    stop = 22 if fall_only else 43
    deck = f"""Final GDS extracted bi_24t
.include "design.ngspice"
.lib "sm141064.ngspice" {model}
.lib "sm141064.ngspice" diode_{model}
.lib "sm141064.ngspice" res_{model}
.lib "sm141064.ngspice" moscap_{model}
.lib "sm141064.ngspice" mimcap_{model}
.include "norm-pex.spice"
.temp {temp}
Vcore vcore 0 {vdd}
Vio vio 0 {vdd}
Vin a 0 PWL({stimulus})
XP a 0 vio 0 0 vcore pad 0 0 0 vcore 0 y {CELL}
{f'Cload pad 0 {load}p' if load else ''}
.save v(a) v(pad)
.control
set numdgt=12
tran {step}p {stop}n 0 {step}p
wrdata {name}.wave v(a) v(pad)
quit
.endc
.end
"""
    (work / f"{name}.cir").write_text(deck)
    log = run(work, f"{name}.log", ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", f"{name}.cir"])
    result = {"run": name, "vdd_v": vdd, "temp_c": temp, "external_pf": load, "converged": False}
    if "aborted" in log and "Timestep too small" in log:
        result["error"] = next(line for line in log.splitlines() if "Timestep too small" in line)
        return result
    data = [list(map(float, line.split())) for line in (work / f"{name}.wave").read_text().splitlines()]
    if not data or data[-1][0] < (stop - 0.01) * 1e-9 or not all(math.isfinite(x) for row in data for x in row):
        raise ValueError(f"Invalid or incomplete transient in {name}")

    def crossing(column, fraction, rising):
        target = vdd * fraction
        times = []
        for a, b in itertools.pairwise(data):
            low, high = (a[column], b[column]) if rising else (b[column], a[column])
            if low < target <= high:
                ratio = (target - a[column]) / (b[column] - a[column])
                times.append(1e9 * (a[0] + ratio * (b[0] - a[0])))
        if len(times) != 1:
            raise ValueError(f"{name} expected one {fraction} crossing, got {times}")
        return times[0]

    for edge in (("fall",) if fall_only else ("rise", "fall")):
        rising = edge == "rise"
        result[edge + "_ns"] = round(abs(crossing(3, .9, rising) - crossing(3, .1, rising)), 6)
        result["delay_" + edge + "_ns"] = round(crossing(3, .5, rising) - crossing(1, .5, rising), 6)
    result.update(converged=True, min_v=round(min(r[3] for r in data), 6), max_v=round(max(r[3] for r in data), 6))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--pdk-root", type=Path, default=PDK_ROOT, help="Directory containing gf180mcuD")
    parser.add_argument("--stock-magic", action="store_true", help="Run the unmodified extraction deck as a control")
    parser.add_argument("--output", type=Path, default=ROOT / "build/asic/rev3-qualification/pad-pex",
                        help="New directory for the extraction, waveforms and results")
    args = parser.parse_args()
    gds = args.build.resolve() / "backend-final/final/gds/chip_top.gds"
    work = args.output.resolve()
    pdk = args.pdk_root.resolve() / "gf180mcuD"
    work.mkdir(parents=True, exist_ok=False)
    gds_hash = digest(gds)
    reference = extract(gds, pdk, work, stock=args.stock_magic)
    for path in (pdk / "libs.tech/ngspice").iterdir():
        (work / path.name).symlink_to(path)
    cases = [(m, t, c, 10, False) for m, (_, t) in PVT.items() for c in (0, 5, 17.1)]
    cases += [("ss", 125, c, 5, False) for c in (0, 5, 17.1)]
    cases += [("ss", 125, 2, 10, False)]
    # The 125 C unloaded rise may not converge. Keep both the failure and independent controls.
    cases += [("ss", t, 0, step, fall) for step in (5, 10) for t, fall in ((115, False), (125, True))]
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = list(pool.map(lambda case: simulate(work, case), cases))
    if digest(gds) != gds_hash:
        raise ValueError("GDS changed during extraction")
    for row in runs:
        print(row["run"], row.get("rise_ns", "-"), row.get("fall_ns", "-"), row.get("error", ""))
    if any(not row["converged"] and not row["run"].startswith("norm125-ss-0-") for row in runs):
        raise SystemExit(f"Unexpected nonconvergence, see ngspice logs in {work}")
    result = {
        "cell": CELL, "netgen": True, "gds_sha256": gds_hash, "pex_sha256": digest(work / "norm-pex.spice"),
        "pdk": pdk.parent.name.removeprefix("pdk-"), "reference_sha256": digest(reference),
        "magic_deck": json.loads((work / "magic-deck.json").read_text()),
        "corner_model_sha256": digest(work / "sm141064.ngspice"), "input_10_90_ns": 0.2,
        "scope": "Flat C-only extraction, ideal rails, external lumped loads. SL/IE/PU/PD/CS low, OE high. "
                 "10–90% transitions and 50% delays. No distributed wire resistance, package or board.",
        "runs": runs,
    }
    (work / "flat-results.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
