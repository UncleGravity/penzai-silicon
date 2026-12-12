"""Combine the actual powered write sequence with routed-core and pad-current models."""

import argparse
import re

import numpy as np
from core import BASE, LAYOUT, MODELS, OUT, RISE_NS, ROOT, WORK, digest, ir, read, write
from network import Network, inject, local


def data_events(case):
    """Use the five data launches following the five selected rising edges."""
    m = read(BASE / case / "activity.json")
    count = m["high_activity"]["first_cycle_zero_based"]
    start = count * 40000 + 18000
    buf = (BASE / case / "busy.vcd").read_bytes()
    assert b"$var wire 46 & bidir_PAD [45:0]" in buf and b"$var wire 1 ' clk_PAD" in buf
    t = 0
    old = None
    events = []
    for a, b, c in re.findall(rb"(?m)^(?:#(\d+)|b([01zx]+) &|([01])')$", buf):
        if a:
            t = int(a) - start
            if t >= 200000:
                break
        elif b:
            if t >= 0:
                assert old and len(old) == len(b) == 46
                for bit, (x, y) in enumerate(zip(old[::-1], b[::-1])):
                    if x != y:
                        assert {x, y} == {48, 49} and (
                            (bit < 32 and t % 40000 == 23000)
                            or (bit == 40 and t % 40000 == 2000)
                        ), (t, bit, x, y)
                        events.append(
                            (
                                t * 0.001,
                                bit if bit < 32 else 33,
                                "rise" if y == 49 else "fall",
                            )
                        )
            old = b
        elif t >= 0:
            assert t % 40000 == (0 if c == b"1" else 23000)
            events.append((t * 0.001, 32, "rise" if c == b"1" else "fall"))
    assert len([e for e in events if e[1] == 32]) == 10
    return events


def current_events(case):
    """Rebase VCD offsets on the same median register edge as the current templates."""
    return [(stamp + RISE_NS, bit, edge) for stamp, bit, edge in data_events(case)]


def input_mutual(b, sites, profile):
    """Derive mutual inductance between 16 supply wires and 33 measured externally driven signals."""
    bg = ir.bond_geometry
    cfg = bg.PROFILE[profile]
    pos = [*b["pins"][:16], *sites]
    pins = read(bg.GEOMETRY)["boards"]["run-2"]["interface"]["die"]["pads"]
    ws = []
    cells = (LAYOUT / "chip_top.def").read_text().replace(chr(92), "")
    placements = {
        n: (int(x) / 2000, int(y) / 2000, o)
        for n, x, y, o in re.findall(
            r"- (\S+) gf180mcu_ocd_io__\w+ \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+) ;",
            cells,
        )
    }
    for i, num in enumerate(pos):
        x, y, o = placements[b["positions"][num - 1][0]]
        dx, dy = {
            "N": (37.5, 32),
            "FS": (37.5, 318),
            "W": (318, 37.5),
            "FW": (32, 37.5),
        }[o]
        die = np.array([(x + dx) / 1000 - 1.966, 1.2655 - (y + dy) / 1000])
        (finger,) = [
            np.array(p["relative_position_mm"]) for p in pins if p["number"] == str(num)
        ]
        ws.append((finger, die))
    assert np.allclose(ws[:16], b["pairs"][:16])
    if len(ws) % 2:
        ws.append((np.array([20.0, 0.0]), np.array([22.0, 0.0])))
    mat = bg.calculate(ws, *cfg, 64)
    sign = np.repeat([1.0, -1.0], len(ws) // 2)
    mat *= np.outer(sign, sign)
    assert np.max(abs(mat[:16, :16] - np.array(b[profile]["L_nH"])[:16, :16])) < 0.002
    assert np.linalg.eigvalsh(mat)[0] > 0
    return mat[:16, 16 : 16 + len(sites)] * 1e-9


def drive(net, src, case, profile, shift, mutual=True, upper=False):
    b = read(MODELS / "bonds.json")
    names = [p[0] for p in b["positions"]]
    sites = [names.index(f"bidir[{i}].pad") + 1 for i in range(32)] + [1]
    events = current_events(case)
    ready = any(e[1] == 33 for e in events)
    assert not (ready and upper), "READY template is only available at the low bias"
    if ready:
        sites.append(53)
    # Clock input is upstream of the reference median FF. Nominal host launches
    # data 4 ns before the delayed falling clock. Shift sweeps test this approximation.
    _, leaf = ir.power_edges._arrivals((BASE / case / "busy-edges.log").read_text())
    templates = WORK / ("pads-high" if upper else "pads")
    pulse = {
        (c, e): dict(np.load(templates / f"{c}-{e}/currents.npz"))
        for c in ("in_s", "bi_24t")
        for e in ("rise", "fall")
    }
    if upper:
        assert all(
            read(templates / f"{c}-{e}/summary.json")["dc_V"] == 3.442 for c, e in pulse
        )
    if ready:
        for edge in ("rise", "fall"):
            pulse["ready", edge] = dict(np.load(WORK / "pads/ready" / f"{edge}.npz"))
    t = np.arange(len(src)) * net.dt
    pin = np.zeros((len(t), len(sites)))
    for stamp, i, edge in events:
        offset = shift[i] if i < 32 and isinstance(shift, list) else shift
        center = (stamp - leaf + (offset if i < 32 else 0)) * 1e-9
        if i == 33:
            # READY activity is timestamped 2 ns after the rising clock in
            # the powered digital capture. Keep that delay as a proxy.
            center = stamp * 1e-9
        z = pulse["bi_24t" if i < 32 else ("in_s" if i == 32 else "ready"), edge]
        lo, hi = t.searchsorted([center + z["time"][0], center + z["time"][-1]])
        sl = slice(lo, hi)
        p, g, v, s, a = (
            np.interp(t[sl] - center, z["time"], w) for w in z["injection"].T
        )
        src[sl, net.node("vp" + str(sites[i]))] += p
        src[sl, net.node("vn" + str(sites[i]))] += g
        for j in range(3):
            src[sl, j] += v / 3
            src[sl, j + net.n] += s / 3
        pin[sl, i] -= a
    if mutual:
        L = input_mutual(b, sites, profile)
        emf = -np.diff(pin, axis=0, prepend=0.0) @ L.T / net.dt
        src[:, [net.node(f"bond{i}") for i in range(16)]] += emf
    return {
        "median_ff_delay_ns": leaf,
        "first_register_rise_ns": RISE_NS,
        "data_vs_pad_fall_ns": shift,
        "events": events,
        "data_transitions": [
            sum(1 for stamp, i, edge in events if i < 32 and int(stamp // 40) == j)
            for j in range(5)
        ],
    }


def execute(
    case,
    index,
    tag,
    step=5,
    profile="high",
    shift=-4,
    mode="measured",
    bypass=47.0,
    lcon=0.6,
    cscale=1.0,
    mutual=True,
    save=False,
    bond_ohm=None,
    precycles=0,
    upper=False,
    core_scale=1.0,
):
    dest = OUT / case / f"{tag}-{index}"
    dest.mkdir(parents=True, exist_ok=True)
    m = dict(np.load(OUT / case / "mesh.npz"))
    r = read(BASE / case / "transient-ir-report.json")
    for path, h in read(OUT / case / "inputs.json").items():
        assert digest(ROOT / path) == h, path
    net = Network(m, step * 1e-12)
    dc = 3.442 if upper else r["v_src_low_minus_ripple_V"]
    assert 1 <= core_scale <= 1.1 and (
        mode == "measured" or (not upper and core_scale == 1)
    )
    if mode == "baseline":
        net.baseline(r)
    else:
        net.package(profile, lcon, bypass, cscale)
        if bond_ohm is not None:
            assert np.isfinite(bond_ohm) and bond_ohm > 0
            for i in range(16):
                j = net.node(f"bond{i}")
                net.g[j, j] = bond_ohm
    src = inject(net, case, index, step, m)
    if core_scale != 1.0:
        src *= core_scale
    info = {}
    if mode == "measured":
        info = drive(net, src, case, profile, shift, mutual, upper)
    state, res = net.integrate(src, precycles=precycles)
    retain = save or (tag == "measured" and index in (0, 2))
    summary = local(net, state, m, src, dc, dest, keep_currents=retain)
    if upper:
        high = np.load(dest / "extrema.npz")["max_V"]
        summary["logic_high_ps"] = float(np.count_nonzero(high[:, 16] > 3.6) * step)
        summary["sram_high_ps"] = float(
            np.count_nonzero(high[:, :16].max(axis=1) > 3.6) * step
        )
    ref = r["transient_cases"][index]
    if mode == "baseline":
        assert step == 5 and abs(summary["min_V"] - ref["min_vdd_minus_vss_V"]) < 1e-6
        assert abs(summary["min_sram_V"] - ref["min_sram_V"]) < 1e-6
    else:
        p, g = [
            state[:, [net.node(f"{name}{j}") for j in range(1, 73)]]
            for name in ("vp", "vn")
        ]
        bonds = state[:, [net.node(f"bond{j}") for j in range(16)]]
        lines = [
            (int(re.match(r"Lcon(\d+)", s)[1]), j)
            for s, j in net.names.items()
            if s.startswith("Lcon")
        ]
        contacts = state[:, [j for _, j in lines]]
        if retain:
            np.savez_compressed(
                dest / "package.npz",
                bonds_A=bonds,
                contacts_A=contacts,
                contact_ids=[i for i, j in lines],
                dvdd_V=p + dc,
                dvss_V=g,
            )
        summary.update(
            bond_ohm=bond_ohm,
            io_below_3V_ps=float(np.count_nonzero((p - g).min(axis=1) + dc < 3) * step),
            io_above_3V63_ps=float(
                np.count_nonzero((p - g).max(axis=1) + dc > 3.63) * step
            ),
            io_min_V=float((p - g).min() + dc),
            io_max_V=float((p - g).max() + dc),
            io_wire_abs_mean_mA=(1e3 * np.abs(bonds[:, :10]).mean(axis=0)).tolist(),
            max_contact_abs_mean_mA=float(1e3 * np.abs(contacts).mean(axis=0).max()),
        )
    summary.update(
        case=case,
        profile=profile,
        step_ps=step,
        mode=mode,
        periodic_cycles=precycles,
        additional_core_scale=core_scale,
        upper_bias_templates=upper,
        drive=info,
        cap_nf=bypass,
        contact_nh=lcon,
        io_cap_scale=cscale,
        mutual=mutual,
        current_profile=ref["profile"],
        sram_skew=ref["skew_bound"],
        baseline_V=ref["min_vdd_minus_vss_V"],
        matrix_residual=res,
    )
    write(dest / "summary.json", summary)
    print(
        case,
        tag,
        index,
        "min",
        summary["min_V"],
        "sram",
        summary["min_sram_V"],
        "io",
        summary.get("io_min_V"),
        summary.get("io_max_V"),
        "residual",
        res,
        flush=True,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case")
    ap.add_argument("tag")
    ap.add_argument("indices", nargs="+", type=int, choices=range(4))
    ap.add_argument(
        "--mode", choices=("baseline", "quiet", "measured"), default="measured"
    )
    ap.add_argument("--profile", choices=("center", "high", "low"), default="high")
    ap.add_argument("--step", type=float, choices=(1.25, 2.5, 5, 10, 20), default=5)
    ap.add_argument("--shift", type=float, default=-4.0)
    ap.add_argument(
        "--upper",
        action="store_true",
        help="Use 3.442 V and matching high-bias input templates",
    )
    ap.add_argument(
        "--core-scale",
        type=float,
        default=1.0,
        help="Additional core and SRAM current sensitivity, 1.0–1.1",
    )
    ap.add_argument(
        "--precycles",
        type=int,
        choices=range(6),
        default=0,
        help="Initialize from this many cycles aligned with the start of the capture.",
    )
    ap.add_argument("--bypass", type=float, default=47.0)
    ap.add_argument("--lcon", type=float, default=0.6)
    ap.add_argument(
        "--bond-ohm", type=float, help="Fixed per-supply-wire resistance sensitivity"
    )
    ap.add_argument("--cscale", type=float, default=1.0)
    ap.add_argument("--no-mutual", dest="mutual", action="store_false")
    ap.add_argument(
        "--save",
        action="store_true",
        help="Retain currents for a follow-up EM analysis",
    )
    options = vars(ap.parse_args())
    for i in options.pop("indices"):
        execute(index=i, **options)
