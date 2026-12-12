"""Exercise the actual 6T storage cell and column pass/precharge transistors.

Replay time_ns, min_V[:, 0:16] from a recorded 5-cycle power solve. The
selected bitline retains a 128-cell load. Identically initialized, unselected
cells can be combined by parallel device multiplicity in the absence of
mismatch. --explicit disables this reduction for comparison. The wordline,
write stimulus and output sampling are external to this sensitivity test.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
MACRO = "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"
CELL = "x018SRAM_cell1_3v1024x8m81"
PASS = "ypass_gate_3v1024x8m81"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(t, v):
    """Piecewise-linear reduction with a 0.5 mV error bound."""
    ix = {0, len(t) - 1}
    todo = [(0, len(t) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a <= 1:
            continue
        interp = v[a] + (v[b] - v[a]) * (t[a + 1 : b] - t[a]) / (t[b] - t[a])
        error = abs(v[a + 1 : b] - interp)
        if error.max() > 5e-4:
            c = int(a + 1 + error.argmax())
            ix.add(c)
            todo.extend(((a, c), (c, b)))
    ix = sorted(ix)
    assert np.max(abs(np.interp(t, t[ix], v[ix]) - v)) <= 5.001e-4
    return "Vrail vdd 0 PWL(" + "".join(f"\n+ {t[i]:.10g}n {v[i]:.10g}" for i in ix) + ")"


def pwl(name, windows):
    points = [(0.0, 0)]
    for start, end in windows:
        points.extend([(start - 0.10, 0), (start + 0.10, 1), (end - 0.10, 1), (end + 0.10, 0)])
    return [
        f"V{name}ctl {name}ctl 0 PWL(" + " ".join(f"{x:.7f}n {y}" for x, y in points) + ")",
        f"B{name} {name} 0 V=v(vdd)*v({name}ctl)",
    ]


def make_deck(opts, path, t, v, ops):
    raw = path.read_text().replace("\n+", " ")
    bitcell = next(p.split(".ends")[0] for p in raw.split(".subckt ") if p.startswith(CELL + " "))
    assert bitcell.splitlines()[0].split()[1:] == ["vdd", "wr", "bl", "br", "vss"]
    assert f".subckt {PASS} vdd ypass pcb bb b db d vss" in raw
    lines = [
        "6T bitline replay",
        '.include "design.ngspice"',
        f'.lib "sm141064.ngspice" {opts.corner}',
        f'.include "{path}"',
        f".temp {opts.temp}",
        replay(t, v),
        f"Xsel vdd wl bl br 0 {CELL}",
        f"Xpass vdd select pre br bl dr dl 0 {PASS}",
    ]
    lines += [f".ic v(xsel.net1)={v[0] * opts.initial} v(xsel.net2)={v[0] * (1 - opts.initial)}"]
    for count, state in [(63, 0), (64, 1)]:
        # Preserve each device's geometry. Parallel replicas have identical terminal voltages.
        key = f"off{state}"
        if opts.explicit:
            names = [f"{key}_{i}" for i in range(count)]
            model = CELL
        else:
            names = [key]
            model = f"load{count}"
            copy, n = re.subn(r"\bm=1\b", f"m={count}", bitcell.replace(CELL, model, 1))
            assert n == 6
            lines += [".subckt " + copy, ".ends"]
        for name in names:
            lines += [
                f"X{name} vdd 0 bl br 0 {model}",
                f".ic v(x{name}.net1)={v[0] * state} v(x{name}.net2)={v[0] * (1 - state)}",
            ]
    lines += pwl("wl", [(edge, edge + opts.width) for edge, _ in ops])
    lines += pwl("pre", [(edge - 1.3, edge + opts.width + 1.0) for edge, _ in ops])
    lines += pwl("select", [(edge - 0.9, edge + opts.width + 0.6) for edge, _ in ops])
    # The pass gate connects the selected bitline to external write and sample nodes.
    for bit, name in [(0, "dl"), (1, "dr")]:
        lines += pwl("pull" + name, [(edge - 0.65, edge + opts.width + 0.35) for edge, op in ops if op == bit])
        lines += [
            f"Bwr{name} {name} 0 I=v({name})*v(pull{name}ctl)/{opts.ron}",
            f"C{name} {name} 0 25f",
            f"R{name} {name} 0 100g",
            f"Bpc{name} {name} vdd I=v({name},vdd)*(1-v(prectl))/{opts.ron}",
        ]
    suffix = "_0" if opts.explicit else ""
    signals = (
        "v(vdd) v(wl) v(bl) v(br) v(dl) v(dr) v(xsel.net1) v(xsel.net2) "
        + f"v(xoff0{suffix}.net1) v(xoff1{suffix}.net1)"
    )
    lines += [
        ".options method=gear maxord=2 itl4=100 reltol=0.001 abstol=1e-11 vntol=1e-6",
        ".save " + signals,
        ".control",
        "set wr_vecnames",
        "set wr_singlescale",
        "set numdgt=12",
        f"tran {opts.step}p {t[-1]:.9f}n 0 {opts.step}p",
        "wrdata wave.dat " + signals,
        "quit",
        ".endc",
        ".end",
    ]
    return "\n".join(lines) + "\n"


def measure(work, t, v, ops, opts):
    log = (work / "ngspice.log").read_text().lower()
    if "ngspice-47 done" not in log or any(
        x in log for x in ["timestep too small", "aborted", "fatal error", "error:"]
    ):
        raise RuntimeError("Failed or incomplete ngspice run at " + str(work))
    w = np.loadtxt(work / "wave.dat", skiprows=1)
    assert np.isfinite(w).all() and w.shape[1] == 11
    ts, power, wl, _bl, _br, dl, dr, q, qb, zero, one = w.T
    ts = ts * 1e9
    assert ts[-1] >= t[-1] - 0.001 and np.max(abs(np.interp(ts, t, v) - power)) < 0.0006
    assert np.count_nonzero(np.diff(wl > power * 0.5)) == 2 * len(ops)
    off_margin = min(np.min(0.3 * power - zero), np.min(one - 0.7 * power))
    result = {"unselected_margin_V": float(off_margin), "operations": [], "rows": len(ts)}
    state = opts.initial
    for edge, op in ops:
        if op is not None:
            state = op
        interval = (ts >= edge) & (ts < edge + opts.width)
        hold = (ts > edge + opts.width + 0.4) & (ts <= min(ts[-1], edge + 35))
        high, low, diff = (q, qb, dl - dr) if state else (qb, q, dr - dl)
        item = {
            "t_ns": float(edge),
            "operation": "read" if op is None else "write",
            "expected": state,
            "held_margin_V": float(
                min(np.min(high[hold] - 0.7 * power[hold]), np.min(0.3 * power[hold] - low[hold]))
            ),
        }
        if op is None:
            item["read_diff_1ns_V"] = float(np.interp(edge + 1, ts, diff))
            item["disturbed_low_V"] = float(max(low[interval]))
            item["read_cell_margin_V"] = float(min(high[interval] - low[interval]))
        else:
            crossings = np.flatnonzero(
                (ts[:-1] >= edge - 0.1)
                & (ts[:-1] <= edge + opts.width)
                & (high[:-1] <= low[:-1])
                & (high[1:] > low[1:])
            )
            item["write_crossings"] = len(crossings)
            if len(crossings) == 1:
                k = crossings[0]
                d = high - low
                item["write_ns"] = float(ts[k] - edge - d[k] * (ts[k + 1] - ts[k]) / (d[k + 1] - d[k]))
        result["operations"].append(item)
    result["passed"] = bool(
        off_margin > 0
        and all(
            x["held_margin_V"] > 0
            and x.get("write_crossings", 1) == 1
            and x.get("read_diff_1ns_V", 1) > 0
            and x.get("read_cell_margin_V", 1) > 0
            for x in result["operations"]
        )
    )
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdk", type=Path, default=ROOT / "artifacts/pdk-18519922/gf180mcuD")
    ap.add_argument("--ngspice", default="ngspice")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rail", type=Path, required=True)
    ap.add_argument("--fixed", type=float)
    ap.add_argument("--initial", type=int, choices=[0, 1], default=1)
    ap.add_argument("--offset-ns", type=float, default=0.0)
    ap.add_argument("--skew-ns", type=float, default=-1.27773333)
    ap.add_argument("--width", type=float, default=4.0)
    ap.add_argument("--step", type=float, default=25.0)
    ap.add_argument("--ron", type=float, default=120.0)
    ap.add_argument("--read-first", action="store_true")
    ap.add_argument("--explicit", action="store_true")
    ap.add_argument("--corner", choices=["ss", "ff", "typical", "fs", "sf"], default="ss")
    ap.add_argument("--temp", type=float, default=125)
    a = ap.parse_args()
    w = a.out.resolve()
    w.mkdir(parents=True, exist_ok=True)
    net = a.pdk.resolve() / "libs.ref/gf180mcu_ocd_ip_sram/spice" / (MACRO + ".spice")
    pd = a.pdk.resolve() / "libs.tech/ngspice"
    for f in pd.iterdir():
        if f.is_file() and not (w / f.name).exists():
            (w / f.name).symlink_to(f)
    raw = np.load(a.rail)
    t = raw["time_ns"]
    taps = raw["min_V"][:, :16]
    site = int(np.argmin(taps.min(axis=0)))
    v = taps[:, site] if a.fixed is None else np.full_like(t, a.fixed)
    assert min(v) > 2.6 and max(v) < 3.7 and len(t) == len(v)
    commands = [1 - a.initial, None, a.initial, None, None]
    if a.read_first:
        commands = [None] + commands[:-1]
    ops = [(10.0 + a.skew_ns + a.offset_ns + 40.0 * i, op) for i, op in enumerate(commands)]
    assert ops[0][0] > 2 and ops[-1][0] + a.width < t[-1] - 1
    exe = Path(shutil.which(a.ngspice) or a.ngspice).resolve(strict=True)
    deck = w / "deck.cir"
    deck.write_text(make_deck(a, net, t, v, ops))
    with (w / "ngspice.log").open("w") as log:
        subprocess.run(
            [str(exe), "-n", "-D", "ngbehavior=hsa", "-b", deck.name],
            cwd=w,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            env={**os.environ, "OMP_NUM_THREADS": "1"},
        )
    result = measure(w, t, v, ops, a)
    result.update(
        site=site,
        supply_V=[float(v.min()), float(v.max())],
        options=vars(a),
        sha256={
            str(x): sha(x)
            for x in [net, pd / "sm141064.ngspice", pd / "sm141064.spice", exe, a.rail, deck, w / "wave.dat"]
        },
    )
    (w / "result.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(
        w.name,
        result["passed"],
        [round(x.get("write_ns", x.get("read_diff_1ns_V", -1)), 4) for x in result["operations"]],
    )
    if not result["passed"]:
        raise SystemExit("Cell check failed")


if __name__ == "__main__":
    main()
