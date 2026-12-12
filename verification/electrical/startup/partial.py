"""DC input-pin source paths during partial power.

The load on a forced dead rail is a backfeed sensitivity. Neither the PDK
below its operating voltage nor IBIS partial supply behavior is qualified
here. Use the resulting currents for triage only. Source resistance excludes
the socket/wire and is deliberately varied for enabled-drive faults.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PDK = ROOT / "artifacts/pdk-18519922/gf180mcuD"
PEX = ROOT / "build/verification/phase3/physical/direct"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def simulate(out, exe, cell, name, resistors, volts, corner, temp, pd, pex):
    work = out / f"{name}-{corner}-{temp}"
    work.mkdir(exist_ok=True, parents=True)
    for f in pd.iterdir():
        if f.is_file() and not (work / f.name).exists():
            (work / f.name).symlink_to(f)
    symbol = "gf180mcu_ocd_io__" + cell
    pad = pex / f"pad-{cell}/norm-pex.spice"
    record = json.loads((pex / "flat-pads.json").read_text())[symbol]
    assert record["pex"] == sha(pad) and record["lvs"] == "unique"
    connections = "0 0 rail 0 rail 0 pad 0 0 0 rail 0 y" if cell == "bi_24t" else "rail 0 pad 0 0 y rail 0"
    terms = [f"R{i} {net} pad {ohms}" for i, (net, ohms) in enumerate(resistors)]
    deck = work / "deck.cir"
    lines = ["Forced partial rail, one externally biased input", '.include "design.ngspice"']
    lines += [
        f'.lib "sm141064.ngspice" {prefix}{corner}' for prefix in ("", "diode_", "res_", "moscap_", "mimcap_")
    ]
    lines += [
        f'.include "{pad}"',
        f".temp {temp}",
        "Vrail rail 0 0",
        f"Vsrc src 0 {volts}",
        f"Xpad {connections} {symbol}",
        "Cout y 0 0.03p",
        *terms,
        ".options itl1=350 itl2=150 reltol=.0005 abstol=1e-12",
        ".control",
        "set wr_singlescale",
        "set wr_vecnames",
        "set numdgt=12",
        "dc Vrail 0 3.45 .01",
        "wrdata dc.dat v(pad) i(Vsrc) i(Vrail) v(y)",
        "quit",
        ".endc",
        ".end",
    ]
    deck.write_text("\n".join(lines) + "\n")
    with (work / "ngspice.log").open("w") as log:
        subprocess.run(
            [exe, "-n", "-D", "ngbehavior=hsa", "-b", deck.name],
            cwd=work,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            env={**os.environ, "OMP_NUM_THREADS": "1"},
        )
    log = (work / "ngspice.log").read_text().lower()
    data = [list(map(float, s.split())) for s in (work / "dc.dat").read_text().splitlines()[1:]]
    assert len(data) == 346 and "aborted" not in log and "error:" not in log, work
    assert all(abs(i * 0.01 - r[0]) < 1e-6 for i, r in enumerate(data))
    points = {
        str(k / 100): {
            "pin_V": data[k][1],
            "source_uA": -data[k][2] * 1e6,
            "into_rail_uA": data[k][3] * 1e6,
            "pin_over_rail_V": data[k][1] - data[k][0],
        }
        for k in (0, 100, 200, 270, 273, 277, 284, 300, 310, 330)
    }
    result = {
        "name": name,
        "corner": corner,
        "temp_C": temp,
        "cell": cell,
        "volts": volts,
        "resistors": resistors,
        "sha256": {str(x): sha(x) for x in [exe, pad, pd / "sm141064.ngspice", deck, work / "dc.dat"]},
        "points": points,
    }
    (work / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(
        work.name,
        "pad at 0 V, uA into forced rail at 0, 2.77 and 3 V",
        round(points["0.0"]["pin_V"], 5),
        *(round(points[p]["into_rail_uA"], 3) for p in ["0.0", "2.77", "3.0"]),
        flush=True,
    )
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pex", type=Path, default=PEX)
    ap.add_argument("--pdk", type=Path, default=PDK)
    ap.add_argument("--ngspice", default="ngspice")
    a = ap.parse_args()
    exe = Path(shutil.which(a.ngspice) or a.ngspice).resolve(strict=True)
    source = [("src", 10000)]
    cases = [
        ("bi_24t", "armed-cs", source),
        ("bi_24t", "disarmed-cs", [("0", 10000)]),
        ("bi_24t", "socket-cs", [("rail", 10000)]),
        ("bi_24t", "cs-enabled", source + [("src", 10)]),
        ("bi_24t", "data-enabled", [("src", 78), ("0", 10000)]),
        ("in_c", "reset-enabled", [("src", 51.2), ("0", 10000)]),
        ("in_s", "clock-enabled", [("src", 78), ("0", 10000)]),
    ]
    collection = []
    for corner, temp in [("typical", 25), ("ss", 125), ("ff", -40)]:
        for cell, name, resistors in cases:
            collection.append(
                simulate(
                    a.out.resolve(),
                    exe,
                    cell,
                    name,
                    resistors,
                    3.3,
                    corner,
                    temp,
                    a.pdk.resolve() / "libs.tech/ngspice",
                    a.pex.resolve(),
                )
            )
    (a.out / "summary.json").write_text(json.dumps(collection, indent=2) + "\n")


if __name__ == "__main__":
    main()
