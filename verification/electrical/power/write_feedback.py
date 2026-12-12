"""Couple the Q8 write capture to active data and clock receivers in ngspice."""

import argparse
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import write_grid
from core import BASE, LAYOUT, MODELS, OUT, PDK, RISE_NS, ROOT, digest, ir, read, write
from feedback import run
from models import verify_models
from network import loads
from readback import SOLVERS, raw_read
from replay import data_events

CASE = "q8-step"


def sites(b):
    names = [p[0] for p in b["positions"]]
    return [names.index(f"bidir[{i}].pad") + 1 for i in range(32)] + [1]


def package(dc, bonds, profile):
    """Reuse the verified supply, PCB, clamps and I/O ring. Terminate quiet sites once."""
    lines = (MODELS / "deck.cir").read_text().split(".subckt out0")[0].splitlines()
    b = read(MODELS / "bonds.json")
    pins = bonds["pins"]
    active = sites(b)
    L = np.array(bonds[profile]["L_nH"])
    R = bonds[profile]["R85_ohm"]
    assert pins[:16] == b["pins"][:16] and pins[16:] == active
    core = pins[10:16]
    quiet = [
        i
        for i, (_, kind) in enumerate(b["positions"], 1)
        if i not in active and kind in ("bi_24t", "in_s", "in_c")
    ]
    out = []
    for line in lines:
        if line.startswith(("Cin", "Ccore ", "Icore ")):
            continue
        if line.startswith("Vsource "):
            line = f"Vsource mbU12_6 0 {dc}"
        if line.startswith('.include "pad.inc"'):
            line = '.include "bi_24t.spice"\n.include "in_s.spice"'
        if line.startswith(("Lbw", "Rbw")):
            p = int(line.split()[0][3:])
            if p not in pins[:16]:
                continue
            i = pins.index(p)
            line = (
                line.rsplit(" ", 1)[0]
                + " "
                + (str(R[i]) if line.startswith("Rbw") else f"{L[i, i]}n")
            )
            if p in core and line.startswith("Lbw"):
                j = core.index(p)
                line = line.replace(
                    "vcore" if j < 3 else "gcore", f"pg{'v' if j < 3 else 'g'}{j % 3}"
                )
        if line.startswith("Kbw") and any(
            int(x[3:]) not in pins[:16] for x in line.split()[1:3]
        ):
            continue
        if line.startswith("Kbw"):
            i, j = [pins.index(int(x[3:])) for x in line.split()[1:3]]
            line = (
                line.rsplit(" ", 1)[0] + f" {L[i, j] / np.sqrt(L[i, i] * L[j, j]):.15g}"
            )
        out.append(line)
    assert sum(x.startswith("Kbw") for x in out) == 120
    assert sum(x.startswith("Rir") for x in out) == 4890
    assert sum(x.startswith("Cir") for x in out) == 228
    for p in quiet:
        for side in "PND":
            template = next(x for x in lines if x.startswith(f"Cin{side}1 "))
            out.append(re.sub(r"(?<=[PNDpn])1\b", str(p), template))
    out += ['.include "grid.inc"', '.include "inputs.inc"']
    out.extend(f".save v(vp{p}) v(vn{p})" for p in range(1, 73))
    out.extend(f".save i(Lbw{p})" for p in pins)
    return out


def receivers(active, loads_pf):
    out = []
    for p, c in zip(active, loads_pf, strict=True):
        if p == 1:
            out.append(
                "Xin1 vp1 vn1 p1 gcore gcore y1 vcore gcore gf180mcu_ocd_io__in_s"
            )
        else:
            out.append(
                f"Xin{p} gcore gcore vp{p} vn{p} vcore gcore p{p} gcore gcore gcore vcore gcore y{p} gf180mcu_ocd_io__bi_24t"
            )
        out.extend([f"Cload{p} y{p} gcore {c}p", f".save v(p{p}) v(y{p})"])
    return out


def deck(
    dest,
    dc,
    bonds,
    lines,
    loads_pf,
    stop,
    step,
    guard,
    klu=True,
    profile="center",
    seed=True,
):
    pins = bonds["pins"]
    assert len(pins) == len(set(pins)) == 49
    for f in (PDK / "libs.tech/ngspice").glob("*.ngspice"):
        (dest / f.name).symlink_to(f.resolve())
    sys.path.insert(0, str(ROOT / "verification/electrical/pads"))
    from receivers import inputs

    pex = inputs(MODELS, dict.fromkeys(["1", "2", "44"], 0.025))
    for kind, sub in [("bi_24t", pex[6]), ("in_s", pex[0])]:
        name = kind + ".spice"
        (dest / name).write_text(sub.replace("_probe", ""))
        check = read(MODELS / "flat-pads.json")["gf180mcu_ocd_io__" + kind]
        assert digest(MODELS / name) == check["pex"] and check["lvs"] == "unique"
    write(dest / "bonds.json", bonds)
    (dest / "inputs.inc").write_text(
        "\n".join(lines + receivers(pins[16:], loads_pf)) + "\n"
    )
    body = package(dc, bonds, profile)
    if seed:
        from write_drives import BASE as SOURCE

        for j, p in enumerate(pins[16:]):
            log = (SOURCE / f"cal{j}/log").read_text()
            for name, volts in re.findall(
                r"(?m)^xchip\.([aw]_\w+_int)[ \t]+([\de.+-]+)$", log
            ):
                body.append(
                    f".nodeset v(xin{p}.{name})={float(volts) * dc / 3.442:.9g}"
                )
            body.append(f".nodeset v(y{p})={0 if p == 1 else dc}")
        for p in range(1, 73):
            body.append(f".nodeset v(vp{p})={dc} v(vn{p})=0")
        body.append(f".nodeset v(vcore)={dc} v(gcore)=0")

    solver = "klu" if klu else ""
    body += [
        f".options {solver} itl1=80 rshunt=1e11 gmin=1e-11 method=gear maxord=2 itl4=100 reltol=0.0005 abstol=1e-11 vntol=1e-6",
        f".options minbreak={guard}p",
        f".tran {step}p {stop}n 0 {step}p",
        ".control",
        "run",
        "write signals.raw",
        "quit",
        ".endc",
        ".end",
    ]
    body[0] = "Q8 five-cycle simultaneous write, distributed chip and package"
    (dest / "deck.cir").write_text("\n".join(body) + "\n")


def prepare(
    dest,
    bias,
    launch,
    index,
    matched=False,
    profile="center",
    step=12,
    guard=0.75,
    klu=True,
    seed=True,
):
    if not __debug__:
        raise ValueError("Enable assertions")
    import write_drives

    verify_models()
    folder = OUT / CASE
    a = read(BASE / CASE / "activity.json")
    assert (
        a["mode"] == "powered_gate"
        and a["status"] == "PASS"
        and not a["forced_gate_pins"]
    )
    assert a["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert a["vcd_sha256"] == digest(BASE / CASE / "busy.vcd")
    assert a["sram_commands"] == [[1, "write"]] * 5
    assert a["high_activity"]["cycles"] == 5
    for path, h in read(folder / "inputs.json").items():
        assert digest(ROOT / path) == h, path
    events = data_events(CASE)
    assert len(events) == 170
    for j in range(5):
        assert (j * 40, 32, "rise") in events and (j * 40 + 23, 32, "fall") in events
        assert all(
            (j * 40 + 23, b, "rise" if j % 2 else "fall") in events for b in range(32)
        )
    _, leaf = ir.power_edges._arrivals((BASE / CASE / "busy-edges.log").read_text())
    dc = 3.294495 if bias == "low" else 3.442
    scale = 1.04303 if bias == "stress" else 1.0
    write_drives.verify()
    header = read(write_drives.BASE / "launch.json")
    offsets = -4.0 if launch == "aligned" else header["offsets_ns"][launch]
    lines, bonds, channels = write_drives.build(
        offsets, RISE_NS - leaf, cycles=5, matched=matched, profile=profile
    )
    dest.mkdir(parents=True)
    mesh = dict(np.load(folder / "mesh.npz"))
    q = loads(CASE, index, 5, mesh) * scale
    grid = write_grid.prepare(dest, mesh, q)
    assert grid["stop_ns"] == 200
    write(dest / "channels.json", channels)
    deck(
        dest,
        dc,
        bonds,
        lines,
        [r["load_pf"] for r in channels],
        200,
        step,
        guard,
        klu,
        profile,
        seed,
    )
    solver = digest(Path(shutil.which("ngspice")))
    assert SOLVERS[solver] == "stock-47"
    files = {f.name: digest(f) for f in dest.iterdir() if f.is_file()}
    write(
        dest / "params.json",
        {
            "params": {"dc": dc, "stop": 200},
            "index": index,
            "pre_ns": 0.0,
            "profile": profile,
            "scale": scale,
            "launch": launch,
            "offsets_ns": offsets,
            "matched": matched,
            "leaf_ns": leaf,
            "first_rise_ns": RISE_NS,
            "simulator_sha256": solver,
            "step_ps": step,
            "minbreak_ps": guard,
            "klu": klu,
            "seed": seed,
            "files": files,
            "fpga": header["sha256"],
            "capture": a["high_activity"],
            "netlist_sha256": a["netlist_sha256"],
            "def_sha256": digest(LAYOUT / "chip_top.def"),
            "vcd_sha256": a["vcd_sha256"],
        },
    )
    print("prepared", dest, dc, index, launch, flush=True)


def check_edges(t, signal, targets, levels):
    """Check polarity and exactly one crossing per edge at each requested threshold."""
    from analyse import edges

    crossings = [edges(t, signal, x) for x in levels]
    high = targets[0][1] == "fall"
    ok = signal[0] > levels[-1] if high else signal[0] < levels[0]
    if len(targets) % 2:
        high = not high
    ok = ok and (signal[-1] > levels[-1] if high else signal[-1] < levels[0])
    for times in crossings:
        if len(times) != len(targets):
            ok = False
            continue
        for stamp, (expect, direction) in zip(times, targets, strict=True):
            j = t.searchsorted(stamp)
            if (
                not (0 < j < len(t))
                or abs(stamp - expect) > 8
                or (signal[j] > signal[j - 1]) != (direction == "rise")
            ):
                ok = False
    return bool(ok), crossings[len(levels) // 2]


def inspect_bus(t, v, channels):
    from analyse import duration

    feed = v["vcore"] - v["gcore"]
    assert feed.min() > 0
    rows = []
    for row in channels:
        site = row["site"]
        targets = row["pad_targets_ns"]
        a = v[f"p{site}"]
        vn = v[f"vn{site}"]
        vp = v[f"vp{site}"]
        y = (v[f"y{site}"] - v["gcore"]) / feed
        # Use the fixed 1.65 V die midpoint for phase correlation. The
        # actual logic check is relative to the moving core supply.
        pin_ok, mid = check_edges(t, a, targets, [1.65])
        ok, crossings = check_edges(t, y, targets, [0.3, 0.5, 0.7])
        j = np.argmin(a - vn)
        k = np.argmax(a - vp)
        rows.append(
            {
                "site": site,
                "signal": row["signal"],
                "receiver_ok": ok,
                "pad_midpoint_ok": pin_ok,
                "pad_ns": mid,
                "receiver_ns": crossings,
                "under_V": max(0.0, float(vn[j] - a[j])),
                "over_V": max(0.0, float(a[k] - vp[k])),
                "under_at_ns": float(t[j]),
                "over_at_ns": float(t[k]),
                "below_minus300mV_ns": float(duration(t, vn - a, 0.3)),
                "above_plus300mV_ns": float(duration(t, a - vp, 0.3)),
                "bond_peak_mA": float(1000 * np.max(abs(v[f"i(lbw{site})"]))),
            }
        )
    assert len(rows) == 33 and rows[-1]["site"] == 1
    clock = rows[-1]["pad_ns"]
    out = {
        "receiver_logic": all(r["receiver_ok"] for r in rows),
        "pad_crossings": all(r["pad_midpoint_ok"] for r in rows),
        "input_limits": all(max(r["under_V"], r["over_V"]) <= 0.3 for r in rows),
        "under": max(rows, key=lambda r: r["under_V"]),
        "over": max(rows, key=lambda r: r["over_V"]),
    }
    if out["receiver_logic"]:
        # These are pad receiver midpoints. Clock tree delay and internal
        # data routing are covered separately in the static timing review.
        rising = np.array(rows[-1]["receiver_ns"][::2])
        data = np.array([row["receiver_ns"] for row in rows[:-1]])
        before = float((rising[1:] - data[:, :-1]).min())
        after = float((data - rising).min())
        assert len(rising) == 5 and data.shape == (32, 5)
        out["receiver_before_rise_ns"] = before
        out["receiver_after_rise_ns"] = after
        correct = []
        for row in rows[:-1]:
            y = (v[f"y{row['site']}"] - v["gcore"]) / feed
            levels = np.interp(rising, t, y)
            correct.append(np.all(levels[::2] > 0.7) and np.all(levels[1::2] < 0.3))
        out["receiver_logic"] = bool(all(correct) and min(before, after) > 0)
    if out["pad_crossings"]:
        skew = np.array([r["pad_ns"] for r in rows[:-1]]) - clock[1::2]
        out["data_minus_clock_fall_ns"] = [float(skew.min()), float(skew.max())]
        out["data_spread_ns"] = np.ptp(skew, axis=0).tolist()
        out["clock_rise_error_ps"] = [
            float((x - y[0]) * 1e3)
            for x, y in zip(
                clock[::2], channels[-1]["pad_targets_ns"][::2], strict=True
            )
        ]
    return out, rows


def check_bonds(dest, profile):
    """Read back every wire and coupling from the actual simulator input."""
    import write_drives

    write_drives.verify()
    b = read(dest / "bonds.json")
    reference = read(write_drives.BASE / "bonds.json")
    pins = b["pins"]
    assert pins == reference["pins"] and b[profile] == reference[profile]
    assert pins[16:] == sites(read(MODELS / "bonds.json"))
    lines = (dest / "deck.cir").read_text() + (dest / "inputs.inc").read_text()
    parts = [
        x.split()
        for x in lines.splitlines()
        if x.startswith(("Kbw", "Lbw", "Rbw", "Vcg"))
    ]
    elements = {name: values for name, *values in parts}
    n = len(pins)
    assert len(elements) == len(parts) == 2 * n + n * (n - 1) // 2 + 33
    matrix = np.array(b[profile]["L_nH"])
    for i, p in enumerate(pins):
        launch = f"cobU102_{p}" if i < 16 else f"finger{p}"
        if i < 10:
            pad = f"bp{p}" if i < 5 else f"bn{p}"
        elif i < 16:
            pad = write_grid.FEEDS[i - 10]
        else:
            pad = f"p{p}"
            assert elements[f"Vcg{p}"] == [
                f"cobU102_{b['returns'][i - 16]}",
                f"cg{p}",
                "0",
            ]
        r, l = elements[f"Rbw{p}"], elements[f"Lbw{p}"]
        assert r[:2] == [launch, f"bw{p}"] and l[:2] == [f"bw{p}", pad]
        assert float(r[2]) == b[profile]["R85_ohm"][i]
        assert l[2].endswith("n") and float(l[2][:-1]) == matrix[i, i]
        for j, other in enumerate(pins[:i]):
            a, c, k = elements[f"Kbw{p}_{j}"]
            assert (a, c) == (f"Lbw{p}", f"Lbw{other}")
            assert (
                abs(float(k) * np.sqrt(matrix[i, i] * matrix[j, j]) - matrix[i, j])
                < 1e-12
            )
    return b


def summarize(dest):
    if not __debug__:
        raise ValueError("Enable assertions")
    meta = read(dest / "params.json")
    assert meta["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert meta["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert meta["vcd_sha256"] == digest(BASE / CASE / "busy.vcd")
    assert SOLVERS[meta["simulator_sha256"]] == "stock-47"
    assert meta["first_rise_ns"] == RISE_NS and meta["params"]["stop"] == 200
    for name, h in meta["files"].items():
        assert digest(dest / name) == h, name
    b = check_bonds(dest, meta["profile"])
    t, v = raw_read(dest)
    assert abs(t[0]) < 1e-10 and len(t) > 15000
    mesh = dict(np.load(OUT / CASE / "mesh.npz"))
    q = loads(CASE, meta["index"], 5, mesh) * meta["scale"]
    r = write_grid.recover(dest, mesh, q, t, v, b["pins"][10:16])
    ring = np.array([v[f"vp{p}"] - v[f"vn{p}"] for p in range(1, 73)])
    io = [float(ring.min()), float(ring.max())]
    # The package study's high-bias approximation for on-pad MOS capacitors.
    cap_error = float(
        (
            1
            - np.tanh(
                6.25 * min(io[0], float((v["vcore"] - v["gcore"]).min())) - 4.1875
            )
        )
        * 0.00107
        / 0.002177
    )
    assert cap_error < 1e-7
    bus, rows = inspect_bus(t, v, read(dest / "channels.json"))
    write(dest / "receivers.json", rows)
    r.update(
        source_V=meta["params"]["dc"],
        profile=meta["profile"],
        index=meta["index"],
        launch=meta["launch"],
        matched=meta["matched"],
        scale=meta["scale"],
        io_V=io,
        passes_io_screen=io[0] >= 3.0 and io[1] <= 3.63,
        cap_error=cap_error,
        bus=bus,
        bus_logic=bus["receiver_logic"],
        hashes={
            s: digest(dest / s)
            for s in (
                "params.json",
                "deck.cir",
                "inputs.inc",
                "signals.raw",
                "receivers.json",
                "extrema.npz",
            )
        },
    )
    write(dest / "feedback.json", r)
    print(
        dest.name,
        r["core"],
        io,
        r["residuals"],
        "bus",
        r["bus_logic"],
        "excursion",
        bus["under"]["under_V"],
        bus["over"]["over_V"],
        flush=True,
    )
    return r


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--bias", choices=["low", "high", "stress"], default="stress")
    parser.add_argument(
        "--launch",
        choices=["fast-min", "fast-max", "slow-min", "slow-max", "aligned"],
        default="fast-min",
    )
    parser.add_argument("--index", type=int, choices=range(4), default=0)
    parser.add_argument("--profile", choices=["center", "high"], default="center")
    parser.add_argument("--step", type=float, default=12.0)
    parser.add_argument("--guard", type=float, default=0.75)
    parser.add_argument("--sparse", action="store_true")
    parser.add_argument(
        "--matched",
        action="store_true",
        help="Use matched pad arrivals, removing route delay differences",
    )
    parser.add_argument(
        "--report", action="store_true", help="Recheck a completed transient"
    )
    a = parser.parse_args()
    if not a.report:
        if not 0 < a.step <= 12 or not 0 < a.guard <= 1:
            parser.error("Expected 0 < step <= 12 ps and 0 < guard <= 1 ps")
        prepare(
            a.dest,
            a.bias,
            a.launch,
            a.index,
            a.matched or a.launch == "aligned",
            a.profile,
            a.step,
            a.guard,
            not a.sparse,
        )
        run(a.dest)
    result = summarize(a.dest)
    if not all(
        result[s]
        for s in (
            "passes_current_check",
            "passes_voltage_screen",
            "passes_io_screen",
            "bus_logic",
        )
    ) or not (result["bus"]["input_limits"] and result["bus"]["pad_crossings"]):
        raise SystemExit("A write check failed. See feedback.json.")
