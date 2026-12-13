"""Optional Q2/Q4 return-bus sensitivity using routed FF load pulses on fixed rails."""

import argparse
import re
import subprocess
from contextlib import nullcontext
from functools import lru_cache, partial
from itertools import pairwise

import numpy as np
import rail_fixture
import return_paths
import supply
from core import BASE, MODELS, OUT, PDK, RISE_NS, digest, read, write
from models import DRIVES, verify_models
from replay import input_mutual


def split_bias(scenario):
    """3.44 V core and 3.30 V I/O, each with ±0.5% before the coil."""
    return (3.4572, 3.3165) if scenario == "short-high" else (3.4228, 3.2835)


def pulse_folder(bit, scenario, io_dc=None):
    suffix = "-trim" if rail_fixture.VOLTAGE[scenario] == 3.36675 else ""
    if io_dc is not None:
        suffix = "-split"
        actual = (rail_fixture.VOLTAGE[scenario], io_dc)
        if actual != split_bias(scenario):
            suffix += "-%.6f-%.6f" % actual
    return OUT / "return-pulses" / (scenario + suffix) / str(bit)


def pulse(bit, scenario, io_dc=None):
    """Power the unmodified per-bit pad, CoB, traces, 10k pulldown and remote receiver."""
    dc = rail_fixture.VOLTAGE[scenario]
    vio = dc if io_dc is None else io_dc
    profile, metal = ("center", "cu") if scenario == "short-high" else ("high", "au2")
    b = read(MODELS / "bonds.json")
    site = 45 + bit
    assert b["positions"][site - 1][0] == f"bidir[{bit + 32}].pad" and b["pins"][16 + bit] == site
    # Use the same 85 C material factor as the power bonds.
    updated = read(supply.OVERLAY / f"bonds/{metal}.json")
    ratio = np.array(updated[profile]["R85_ohm"][:16]) / b[profile]["R85_ohm"][:16]
    assert np.allclose(ratio, ratio[0])
    resistance = b[profile]["R85_ohm"][16 + bit] * ratio[0]
    inductance = b[profile]["L_nH"][16 + bit][16 + bit]
    text = (MODELS / "deck.cir").read_text()
    body = text[text.index(f".subckt out{bit} ") : text.index(f".ends out{bit}")] + f".ends out{bit}"
    if bit == 9:
        # VALID is hard high in the receiver deck. Use the same-cell READY ramp as a proxy.
        ramp = re.search(r"4n 0 ([\d.]+)n 3.63 24n 3.63 ([\d.]+)n", (DRIVES / "ready.cir").read_text())
        body = body.replace(
            "Edata a gcore vcore gcore 1",
            f"Vshape drive 0 PWL(0 0 4.0n 0 {ramp[1]}n 1 44.0n 1 {float(ramp[2]) + 20}n 0)\n"
            "Bdata a gcore V=v(drive)*v(vcore,gcore)",
        )
    assert "Vshape drive 0 PWL(0 0 4.0n 0 " in body and " 44.0n 1 " in body
    assert re.search(r"Rbias \S+ 0 10k", body)
    dest = pulse_folder(bit, scenario, io_dc)
    dest.mkdir(parents=True, exist_ok=True)
    for f in [MODELS / "pad.inc", *(PDK / "libs.tech/ngspice").iterdir()]:
        if f.is_file() and not (dest / f.name).exists():
            (dest / f.name).symlink_to(f.resolve())
    lines = text.splitlines()[:9] + [
        body,
        f"Vio vio 0 {vio}",
        "Vg vg 0 0",
        f"Vcore vcore 0 {dc}",
        "Vgc gcore 0 0",
        f"Rbw land bw {resistance}",
        f"Lbw bw pad {inductance}n",
        f"Xpad vcore vio vg rx pad gcore land 0 vcore out{bit}",
        ".options itl4=100 reltol=1e-4 abstol=1e-12 vntol=1e-6 method=gear maxord=2",
        ".control",
        "set wr_singlescale",
        "set numdgt=12",
        "tran 5p 64n 0 5p",
        "wrdata currents.dat v(xpad.a) v(rx) i(vio) i(vg) i(vcore) i(vgc) i(lbw)",
        "quit",
        ".endc",
        ".end",
    ]
    (dest / "deck.cir").write_text("\n".join(lines) + "\n")
    with (dest / "log").open("w") as log:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=dest,
            check=True,
        )
    data = np.loadtxt(dest / "currents.dat")
    t, drive, rx = data.T[:3]
    assert np.isfinite(data).all() and t[-1] >= 63.999e-9 and "aborted" not in (dest / "log").read_text()
    for trace, expected in ((drive, dc), (rx, vio)):
        assert np.allclose(np.interp([1e-9, 40e-9, 63e-9], t, trace), [0, expected, 0], atol=0.1)
    x = data[:, 3:].copy()
    x[:, 4] *= -1  # bond current is positive from finger towards die
    error = float(abs(x.sum(axis=1)).max())
    assert error < 1e-7
    print(scenario, bit, "KCL", error, flush=True)
    np.savez(dest / "pulse.npz", t_ns=t * 1e9, x=x)
    write(
        dest / "check.json",
        {
            "sha256": digest(dest / "deck.cir"),
            "worst_KCL_A": error,
            "dc": dc,
            "io_dc": vio,
            "pulse": digest(dest / "pulse.npz"),
            "rx_min": float(rx.min()),
            "rx_max": float(rx.max()),
        },
    )


@lru_cache
def events(case):
    """Accept only clock plus synchronous return signals in the authenticated window."""
    buf = (BASE / case / "high-activity.vcd").read_bytes()
    assert b"$var wire 46 & bidir_PAD [45:0]" in buf and b"$var wire 1 ' clk_PAD" in buf
    assert b"$timescale\n\t1ps" in buf and b"$comment rail replay origin +8000ps" in buf
    held = 0
    if case == "q8-readback":
        from readback import prove
        held = int(prove(BASE / case)["held_crc"], 16)
    clock, bus = [], []
    for stamp, data, edge in re.findall(rb"(?m)^(?:#(\d+)|b([01zx]+) &|([01])')$", buf):
        if stamp:
            t = int(stamp) / 1000
        elif data:
            assert len(data) == 46 and int(data[-32:], 2) == held
            assert data[:4] == b"z11z" and data[-41:-40] == b"0"  # IRQ high, READY low
            assert t == 0 or (t - RISE_NS) % 40 == 2
            bus.append((t, int(data[-42:-32], 2)))
        elif t:
            clock.append((t, 32, "rise" if edge == b"1" else "fall"))
    assert clock == [(RISE_NS + 40 * k + d, 32, e) for k in range(5) for d, e in ((0, "rise"), (23, "fall"))]
    assert bus[0][0] == 0 and 1 < len(bus) <= 6
    return clock, bus


BITS = (*range(8), 9)  # data and VALID, indexed from bidir[32]


@lru_cache
def fast_log(case, rc=None):
    """Run the FF clock pass, optionally including registered data paths at the chosen RC."""
    layout = supply.LAYOUT
    edges = supply.ir.power_edges
    libs = edges.corner_libs(read(layout.parent / "resolved-config.json"), "ff_n40C_3v60")
    spef = rc or "nom"
    commands = "\n".join(
        [
            *(f"read_liberty {{{lib}}}" for lib in libs),
            f"read_db {{{layout}/chip_top.odb}}",
            f"read_spef {{{layout}/signoff/spef/{spef}.spef}}",
            f"read_sdc {{{layout}/chip_top.sdc}}",
            "set_propagated_clock [all_clocks]",
            *edges.clock_only_arcs(layout),
            "set sta_report_default_digits 8",
            "report_worst_slack -max",
            """foreach n {CLK Y} {
            foreach p [get_pins -hierarchical */$n] {
                puts "PIN [get_full_name $p]"
                report_arrival $p
            }
        }""",
            *(return_paths.commands() if rc else []),
        ]
    )
    name = f"return-data-{rc}" if rc else "return-ff"
    return edges.run_openroad(OUT / case, name, commands, threads=1)


@lru_cache
def launch_offsets(case, mode):
    """Times relative to the median routed register edge. TT extrema need not co-occur."""
    if mode == "vcd":
        return {bit: (2.0, 2.0) for bit in BITS}
    assert mode in ("early", "mid", "ff-early", "ff-late")
    nl = (supply.LAYOUT / "chip_top.pnl.v").read_text()
    log = fast_log(case) if mode.startswith("ff-") else (BASE / case / "busy-edges.log").read_text()
    _, leaf = supply.ir.power_edges._arrivals(log)
    offsets = {}
    for bit in BITS:
        pad = rf"\\bidir\[{32 + bit}\].pad\s+\(\.A\(([^)]+)\)"
        net = re.escape(re.search(pad, nl)[1])
        (driver,) = re.findall(r"(?m)^ \w+ (\w+) \([^;]+?\.Y\(" + net + r"\)[^;]*;", nl)
        arrive = re.search(r"PIN " + driver + r"/Y\n\(link \^\) r ([\d.:]+) f ([\d.:]+)", log)

        def arrival(pair):
            a, b = map(float, pair.split(":"))
            return (a if mode.endswith("early") else b if mode.endswith("late") else (a + b) / 2) - leaf

        offsets[bit] = (arrival(arrive[2]), arrival(arrive[1]))
    return offsets


def centers(case, bus, mode):
    """Place individual or coincident 50% crossings within the selected FF/TT intervals."""
    if mode in return_paths.MODES:
        return {k: t for k, (t, _) in return_paths.data_launch(case, bus, mode, fast_log).items()}
    if mode == "vcd":
        return {}
    offsets = launch_offsets(case, "ff-early" if mode == "ff-common" else mode)
    times = {}
    for (_, old), (stamp, word) in pairwise(bus):
        bits = [(bit, word >> bit & 1) for bit in BITS if (word ^ old) >> bit & 1]
        if mode == "ff-common":
            high = launch_offsets(case, "ff-late")
            a = max(offsets[bit][new] for bit, new in bits)
            b = min(high[bit][new] for bit, new in bits)
            assert a <= b, (case, stamp, a, b)
            print("FF simultaneous 50% launch", stamp, a, b, flush=True)
        for bit, new in bits:
            offset = (a + b) / 2 if mode == "ff-common" else offsets[bit][new]
            times[stamp, bit] = stamp - 2 + offset
    return times


def returns(case, net, skew, upper, profile, io_dc=None):
    """Clock sensitivity as usual, plus the measured per-site return drive."""
    clock, bus = events(case)
    scenario = "short-high" if upper else "short-low"
    vio = rail_fixture.VOLTAGE[scenario] if io_dc is None else io_dc
    timing = centers(case, bus, skew.removeprefix("return-").removesuffix("-trim"))
    packets, m = supply.impulses(case, net, "routed", upper, profile, events=clock)
    b = read(MODELS / "bonds.json")
    sites = [45 + bit for bit in BITS] + [58]
    mutual = input_mutual(b, sites, profile)
    assert b["positions"][57][0] == "bidir[43].pad"
    idx = [b["pins"].index(site) for site in sites]
    ref = np.array(b[profile]["L_nH"])[:16, idx]
    assert abs(mutual * 1e9 - ref).max() < 0.002
    times = net.dt * 1e9 * np.arange(round(200e-9 / net.dt))
    for j, bit in enumerate((*BITS, 11)):
        site = sites[j]
        x = np.zeros((len(times), 5))
        if bit == 11:
            # IRQ is already high at the start. Bound its static pulldown path.
            x[:, 4] = vio / 10000
            x[:, 0] = -x[:, 4]
        else:
            dest = pulse_folder(bit, scenario, io_dc)
            check = read(dest / "check.json")
            assert check["sha256"] == digest(dest / "deck.cir")
            assert check["pulse"] == digest(dest / "pulse.npz") and check["worst_KCL_A"] < 1e-7
            assert check["dc"] == rail_fixture.VOLTAGE[scenario]
            assert check.get("io_dc", check["dc"]) == vio
            line = re.search(
                r"Vshape drive 0 PWL\(0 0 4.0n 0 ([\d.]+)n 1 44.0n 1 ([\d.]+)n", (dest / "deck.cir").read_text()
            )
            widths = (float(line[2]) - 44, float(line[1]) - 4)
            with np.load(dest / "pulse.npz") as z:
                t, wave = z["t_ns"], z["x"]
            idle = [wave[(t >= v - 1) & (t < v + 1)].mean(axis=0) for v in (2, 42)]
            value = (bus[0][1] >> bit) & 1
            x[:] = idle[value]
            for stamp, word in bus[1:]:
                new = (word >> bit) & 1
                if new == value:
                    continue
                edge = 4 if new else 44
                # Preserve VCD stamps. STA arrival estimates reference half of the input ramp.
                start = timing[stamp, bit] - widths[new] / 2 if timing else stamp
                rel = times - start
                inside = (rel >= 0) & (rel < 19)
                x[inside] = np.column_stack([np.interp(rel[inside] + edge, t, col) for col in wave.T])
                # Blend the settled tail into static bias, avoiding a mutual-L derivative kick.
                tail = (rel >= 17) & (rel < 19)
                assert abs(x[tail] - idle[new]).max() < 0.0005
                x[tail] += (idle[new] - x[tail]) * ((rel[tail, None] - 17) / 2)
                x[rel >= 19] = idle[new]
                value = new
        assert abs(x.sum(axis=1)).max() < 1e-7
        packets.append((slice(None), m.shape[1] + j, net.node(f"vp{site}"), net.node(f"vn{site}"), x, None))
    return packets, np.column_stack((m, mutual))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Generate pulses only")
    parser.add_argument("--cases", nargs="+", default=["q2_tile256", "q4_tile256"])
    parser.add_argument(
        "--scenarios", nargs="+", choices=tuple(rail_fixture.VOLTAGE), default=list(rail_fixture.VOLTAGE)
    )
    parser.add_argument("--indices", type=int, nargs="+", default=[2], choices=range(4))
    parser.add_argument(
        "--launch",
        nargs="+",
        choices=("vcd", "early", "mid", "ff-early", "ff-late", "ff-common", *return_paths.MODES),
        default=["vcd"],
    )
    bias = parser.add_mutually_exclusive_group()
    bias.add_argument("--split", action="store_true", help="Use separate 3.44 V core and 3.30 V I/O ±0.5%%")
    bias.add_argument("--trim", action="store_true", help="Use 3.350 V + 0.5%% total on the high side")
    args = parser.parse_args()
    if args.trim:
        if args.scenarios != ["short-high"]:
            parser.error("Use --trim with --scenarios short-high")
        rail_fixture.VOLTAGE["short-high"] = 3.36675
    supply.calibration()
    verify_models()
    for scenario in args.scenarios:
        io_dc = None
        if args.split:
            from split_supply import separate

            rail_fixture.VOLTAGE[scenario], io_dc = split_bias(scenario)
        if args.prepare:
            for bit in BITS:
                pulse(bit, scenario, io_dc)
            continue
        for mode in args.launch:
            if args.trim:
                mode += "-trim"
            for index in args.indices:
                for case in args.cases:
                    print(case, events(case)[1], mode, flush=True)
                    with separate() if args.split else nullcontext():
                        supply.solve(
                            case, index, scenario, f"return-{mode}",
                            packet_source=partial(returns, io_dc=io_dc), io_dc=io_dc,
                        )
