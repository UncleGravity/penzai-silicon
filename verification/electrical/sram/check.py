"""One complete 1024x8 hard-macro schematic at fixed or recorded supply.

A command is stable from 12 ns before its edge until 28 ns after. The clock
period and high interval are the actual 40 ns and 23 ns. No internal nodes
are forced. A deliberately complementary pair of writes precedes readback.
"""

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CELL = "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rail_capture(path, skew_ns):
    """Match the first recorded local rising edge to the 12 ns command edge."""
    import numpy as np

    with np.load(path) as capture:
        t = capture["time_ns"]
        v = capture["min_V"][:, :16]
    assert v.shape == (len(t), 16) and np.all(np.diff(t) > 0)
    assert np.isfinite(t).all() and np.isfinite(v).all() and 2.6 < v.min() < v.max() < 3.7
    index, site = np.unravel_index(v.argmin(), v.shape)
    shift = 12.0 - (10.0 + skew_ns)
    # Four test commands fit into a five-clock recording. If the dip is late,
    # begin at the next full clock interval to keep the actual trough.
    start = 0.0 if t[index] + shift <= 157 else 40.0
    use = t >= start
    assert 0 <= t[use][0] + shift - start < 12 and t[-1] + shift - start > 157
    assert 0 <= t[index] + shift - start <= 157
    return t[use] + shift - start, v[use, site], int(site), start


def supply(opts):
    if opts.rail is None:
        return f"Vsupply vdd 0 {opts.volts}"
    from bitline import replay

    t, v, _, _ = rail_capture(opts.rail, opts.skew_ns)
    return replay(t, v).replace("Vrail ", "Vsupply ", 1)


def input_lines():
    signals = {
        "clk": "PULSE(0 1 11.9n .2n .2n 22.8n 40n)",
        "addr": "PWL(0 0 39.9n 0 40.1n 1 79.9n 1 80.1n 0 119.9n 0 120.1n 1)",
        "read": "PWL(0 0 79.9n 0 80.1n 1)",
    }
    result = []
    for name, source in signals.items():
        result += [f"V{name} {name}_ctl 0 {source}", f"B{name} {name} 0 V=v({name}_ctl)*v(vdd)"]
    result += ["Bcomp comp 0 V=v(vdd)-v(addr)"]
    return result


def bench(macro, opts):
    netlist = macro.read_text().replace("\n+", " ")
    header = next(l for l in netlist.splitlines() if l.startswith(f".subckt {CELL} "))
    pins = {"VSS": "0", "VDD": "vdd", "CLK": "clk", "GWEN": "read", "CEN": "0"}
    for bit in range(10):
        pins[f"A[{bit}]"] = "addr"
    for bit in range(8):
        pins[f"Q[{bit}]"] = f"q{bit}"
        pins[f"D[{bit}]"] = "addr" if bit % 2 == 0 else "comp"
        pins[f"WEN[{bit}]"] = "0"
    assert len(pins) == 39 and set(header.split()[2:]) == set(pins)
    terms = " ".join(pins[p] for p in header.split()[2:])
    signals = " ".join(f"v(q{bit})" for bit in range(8))
    lines = [
        "GF180 full SRAM corner exercise",
        '.include "design.ngspice"',
        f'.lib "sm141064.ngspice" {opts.corner}',
        f'.include "{macro}"',
        f".temp {opts.temp}",
        supply(opts),
        *input_lines(),
        f"Xmem {terms} {CELL}",
    ]
    lines += [f"Cq{i} q{i} 0 {opts.load_pf}p" for i in range(8)]
    lines += [
        ".options method=gear maxord=2 itl4=80 reltol=0.001 abstol=1e-11 vntol=1e-6"
        + (" klu" if opts.klu else ""),
        f".save v(vdd) v(clk) v(addr) v(read) i(Vsupply) {signals}",
        ".control",
        "set wr_vecnames",
        "set wr_singlescale",
        "set numdgt=12",
        f"tran {opts.ps}p 157n 0 {opts.ps}p uic",
        f"wrdata wave.dat v(vdd) v(clk) v(addr) v(read) i(Vsupply) {signals}",
        "quit",
        ".endc",
        ".end",
    ]
    return "\n".join(lines) + "\n"


def evaluate(work):
    data = [list(map(float, s.split())) for s in (work / "wave.dat").read_text().splitlines()[1:]]
    log = (work / "ngspice.log").read_text().lower()
    if (
        not data
        or "ngspice-47 done" not in log
        or not all(len(row) == 14 and all(math.isfinite(x) for x in row) for row in data)
        or data[-1][0] < 156.99e-9
        or any(x in log for x in ("aborted", "timestep too small", "fatal error", "error:"))
    ):
        raise RuntimeError(f"Incomplete ngspice run in {work}")
    rises = [
        b[0] * 1e9
        for i, b in enumerate(data)
        if i and data[i - 1][2] < data[i - 1][1] * 0.5 and b[2] >= b[1] * 0.5
    ]
    assert len(rises) == 4 and all(abs(edge - (12 + 40 * i)) < 0.25 for i, edge in enumerate(rises))
    reads = []
    for edge, expected in [(92, 0xAA), (132, 0x55)]:

        def margin(row, expected=expected):
            return min(
                q - 0.7 * row[1] if expected & 1 << i else 0.3 * row[1] - q for i, q in enumerate(row[6:])
            )

        stable = [r for r in data if edge + 15 <= r[0] * 1e9 <= edge + 24]
        assert len(stable) > 4
        slack = min(map(margin, stable))
        window = [r for r in data if edge <= r[0] * 1e9 <= edge + 24]
        after = max((i + 1 for i, r in enumerate(window) if margin(r) <= 0), default=0)
        values = sorted({sum(int(v > row[1] * 0.5) << i for i, v in enumerate(row[6:])) for row in stable})
        reads.append(
            {
                "edge_ns": edge,
                "expected": expected,
                "values": values,
                "level_margin_V": slack,
                "settled_by_ns_after_edge": window[after][0] * 1e9 - edge if after < len(window) else None,
                "passed": values == [expected] and slack > 0,
            }
        )
    return {"reads": reads, "rows": len(data), "passed": all(r["passed"] for r in reads)}


def compare_supply(work, args):
    """Check the saved supply at simulator times and resolve every 5 ps reference sample."""
    import numpy as np

    t, v, site, start = rail_capture(args.rail, args.skew_ns)
    tw, vw = np.loadtxt(work / "wave.dat", skiprows=1, usecols=(0, 1)).T
    tw *= 1e9
    mask = (t >= tw[0]) & (t <= tw[-1])
    error = max(abs(np.interp(tw, t, v) - vw).max(), abs(np.interp(t[mask], tw, vw) - v[mask]).max())
    assert error < 0.0006, f"Transient waveform error {error} V"
    return {
        "bank": site // 4,
        "lane": site % 4,
        "min_capture_V": float(v.min()),
        "min_simulated_V": float(vw.min()),
        "max_simulated_V": float(vw.max()),
        "max_interpolation_error_V": float(error),
        "source_start_ns": start,
        "worst_source_ns": float(t[v.argmin()] - 2 + args.skew_ns + start),
        "worst_simulated_ns": float(tw[vw.argmin()]),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdk", type=Path, default=ROOT / "artifacts/pdk-18519922/gf180mcuD")
    ap.add_argument("--ngspice", default="ngspice")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--klu", action="store_true", help="Use the optional KLU solver")
    ap.add_argument("--ps", type=float, default=100)
    ap.add_argument("--load-pf", type=float, default=0.1)
    ap.add_argument("--corner", choices=["ss", "ff", "typical"], default="ss")
    ap.add_argument("--temp", type=float, default=125)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--volts", type=float)
    group.add_argument("--rail", type=Path)
    ap.add_argument("--skew-ns", type=float, help="Clock offset of the selected bank at the captured corner")
    args = ap.parse_args()
    if (args.rail is None) != (args.skew_ns is None):
        ap.error("Specify --rail and --skew-ns together")
    if args.rail is None and args.volts is None:
        args.volts = 3.0
    work = args.out.resolve()
    work.mkdir(exist_ok=True, parents=True)
    macro = args.pdk.resolve() / "libs.ref/gf180mcu_ocd_ip_sram/spice" / (CELL + ".spice")
    models = args.pdk.resolve() / "libs.tech/ngspice"
    for f in models.iterdir():
        if f.is_file() and not (work / f.name).exists():
            (work / f.name).symlink_to(f)
    exe = Path(shutil.which(args.ngspice) or args.ngspice).resolve(strict=True)
    deck = work / "deck.cir"
    deck.write_text(bench(macro, args))
    before = time.monotonic()
    with (work / "ngspice.log").open("w") as log:
        subprocess.run(
            [str(exe), "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=work,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            env={**os.environ, "OMP_NUM_THREADS": "1"},
        )
    result = evaluate(work)
    if args.rail is not None:
        result["capture"] = compare_supply(work, args)
    result.update(
        elapsed_s=time.monotonic() - before,
        options=vars(args),
        hashes={
            str(p): digest(p)
            for p in [
                macro,
                models / "sm141064.ngspice",
                models / "sm141064.spice",
                exe,
                deck,
                work / "wave.dat",
                *([args.rail] if args.rail is not None else []),
            ]
        },
    )
    (work / "result.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(result["reads"])
    if not result["passed"]:
        raise SystemExit("Macro read mismatch")


if __name__ == "__main__":
    main()
