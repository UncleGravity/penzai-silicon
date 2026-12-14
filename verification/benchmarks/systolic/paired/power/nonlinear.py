"""Run a V2 Q8 capture with coupled package, receivers, READY and distributed core."""

import argparse
import itertools
import re
import shutil
import tarfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import rail_fixture
import supply
import write_feedback as wf
import write_grid
from core import BASE, LAYOUT, MODELS, OUT, RISE_NS, ROOT, digest, ir, read, write
from models import DRIVES, verify_models
from network import loads
from readback import SOLVERS
from replay import current_events

W = supply.OVERLAY
RELEASE = ROOT / "artifacts/releases/lean-dec9"
COB = Path("hardware/boards/shared/references/cob/cob-geometry.json")
TRACE = "q8-step"
WRITE = TRACE + "_b1-write-fp"
DENSE = TRACE + "_b1-write-mac"
DUAL = TRACE + "_both-read-fp"
Q2_PAIR = "q2_tile256_both-read-fp"
# Alternate VCDs must be explicitly associated with their verified primary dump.
PRIMARY_CAPTURE = {Q2_PAIR: "q2_tile256"}


def calibration():
    """Authenticate the calibration independently of the new layout."""
    assert shutil.disk_usage(OUT).free > 40 * (1 << 30)
    verify_models()
    supply.calibration()
    import write_drives as wd

    manifest = read(wd.BASE / "manifest.json")
    wd.ROOT = W / "fixture"
    wd.LAYOUT = wd.ROOT / "candidate"
    # These archives are inputs to fixture provenance only. The new layout
    # drives all capture, mesh, receiver-load and clock calculations.
    for archive, sha, files in (
        (
            "layout.tar.gz",
            "58145f63d148ca3c9099249aded8dfae8a6d3d2a62999c89fa1c96cb7db15f3c",
            [f"candidate/{name}" for name in manifest["layout"]],
        ),
        (
            "waferspace.tar.gz",
            "b4c1c5c1220aecb11c56d436a75525a83598321920200b3bc9e77bab8574da6e",
            [str(COB)],
        ),
    ):
        if all((wd.ROOT / key).exists() for key in files):
            continue
        assert digest(RELEASE / archive) == sha
        with tarfile.open(RELEASE / archive) as f:
            for key in files:
                item = f.getmember(key)
                assert item.isfile()
                f.extract(item, wd.ROOT, filter="data")
    # Compare every geometry field after the published source path cleanup.
    for key in manifest["boards"]:
        if Path(key) == COB:
            original = read(wd.ROOT / key)
            data = original["boards"]["run-2"]
            data["source"] = Path(data["source"]).name
            assert original == read(ROOT / key)
        else:
            dst = wd.ROOT / key
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                dst.symlink_to(ROOT / key)
            assert dst.resolve() == (ROOT / key).resolve()
    with tarfile.open(W / "write-drives.tar.gz") as t:
        for item in t:
            assert item.isfile()
            if not (wd.BASE / item.name).exists():
                t.extract(item, wd.BASE, filter="data")
    wd.verify()
    assert SOLVERS[digest(Path(shutil.which("ngspice")))] == "stock-47"
    return wd


def model(case):
    """Reuse the pinned grid solver for the selected five-cycle write window."""
    import closed

    primary = PRIMARY_CAPTURE.get(case, TRACE)
    assert digest(BASE / case / "busy.vcd") == digest(BASE / primary / "busy.vcd")
    mesh, meta, report = supply.inputs(case)
    assert meta["vcd_sha256"] == digest(BASE / case / "busy.vcd")
    assert meta["high_activity"]["cycles"] == 5 and report["step_ps"] == 5
    # The archived solver opens the Q8 capture by a fixed relative name.
    # Bind that lookup to the actual primary file so the original SHA and
    # grid-signature checks also run on the mixed Q2 payload.
    class Capture:
        def __truediv__(self, filename):
            assert filename == "q8-step/busy.vcd"
            return BASE / primary / "busy.vcd"

    closed.BASE = Capture() if primary != TRACE else BASE
    closed.mesh = mesh
    closed.loads = lambda _, i, dt, grid: loads(case, i, dt, grid)
    closed.inspect_bus = inspect_bus
    return closed, mesh, meta


def quiet_data(case, events):
    """A held data bit still has a driven level at both ends of the trace."""
    silent = set(range(32)) - {i for _, i, _ in events}
    if not silent:
        return {}
    assert case in PRIMARY_CAPTURE
    trace = (
        (BASE / case / "high-activity.vcd").read_bytes().split(b"#0\n$dumpvars\n", 1)[1]
    )
    words = re.findall(rb"(?m)^b([01xz]{46}) &$", trace)
    held = {}
    for i in silent:
        (bit,) = {w[-1 - i] for w in words}
        assert bit in (48, 49)
        held[i] = bit - 48
    return held


def receiver_lines(wd, channels, events, lines, offsets, leaf, aligned, held):
    """Retain the original circuits, replacing their PWL commands and extracted loads."""
    actual = read(OUT / "loads.json")
    for key in ("chip_top.odb", "chip_top.sdc", "min.spef"):
        assert actual["hashes"][key] == digest(
            (LAYOUT / "signoff/spef" if key == "min.spef" else LAYOUT) / key
        )
    assert len(actual["loads_pf"]) == 33 and [ch["bit"] for ch in channels] == list(
        range(33)
    )
    flight = read(wd.BASE / "flight.json")
    out = "\n".join(lines)
    current = 0
    for j, row in enumerate(channels):
        targets = []
        clock = j == 32
        for t, k, edge in events:
            if j != k:
                continue
            dt = 0 if clock else offsets[j] + (0 if aligned else flight[j][edge])
            targets.append((t - leaf + dt, edge))
        assert all(a[1] != b[1] for a, b in itertools.pairwise(targets))
        if not targets:
            row["held"] = held[j]
        cmds = [(t - row["calibration"]["pad"][edge], edge) for t, edge in targets]
        row.update(
            original_load_pf=row["load_pf"],
            load_pf=actual["loads_pf"][j],
            pad_targets_ns=targets,
            driver_commands_ns=cmds,
        )
        original = (wd.BASE / f"cal{j}/driver.inc").read_text()
        expr = r"(?m)^(V(?:ku|kd) .+?PWL\()([^)]+)\)"

        def command(m, clock=clock, targets=targets, cmds=cmds, row=row):
            # The fixture data templates begin high. A rising first transition
            # requires the opposite steady state from that same CK/DO fixture.
            if not targets:
                # The initial high and the end of the falling edge are the
                # two static driver states in the calibrated IBIS template.
                raw = re.findall(r"\+ (\S+)n (\S+)", m[2])
                assert len(raw) == 1083
                level = raw[0 if row["held"] else 541][1]
                return f"{m[1]}0n {level} 250n {level})"
            if not clock and targets[0][1] == "rise":
                raw = re.findall(r"\+ (\S+)n (\S+)", m[2])
                assert len(raw) == 1083
                term = re.sub(
                    r"\+ (\S+)n (\S+)",
                    lambda x: "+ " + x[1] + "n " + raw[541][1],
                    m[2],
                    count=1,
                )
                return wd.waveform([None, m[1], term], cmds, clock)
            return wd.waveform(m, cmds, clock)

        driver, n = re.subn(expr, command, original)
        assert n == 2
        left = out.index(original.split("Vku ")[0], current)
        right = out.index(f"Xdrv{row['site']} ", left)
        assert (
            re.sub(expr, "", out[left:right]).strip()
            == re.sub(expr, "", original).strip()
        )
        out = out[:left] + driver.rstrip("\n") + "\n" + out[right:]
        current = left + len(driver)
    return out.splitlines()


def ready(d, events, params):
    """Append a 50th wire only if the captured output toggles."""
    edges = [(t, e) for t, bit, e in events if bit == 33]
    if not edges:
        return
    dc = params["params"]["dc"]
    body = (MODELS / "deck.cir").read_text()
    sub = (
        ".subckt out8 "
        + body.split(".subckt out8 ")[1].split(".ends out8")[0]
        + ".ends out8"
    )
    assert "Rbias post_n2 0 10k" in sub and "Edata a gcore vcore gcore 1" in sub
    ramp = re.search(
        r"4n 0 ([\d.]+)n 3.63 24n 3.63 ([\d.]+)n", (DRIVES / "ready.cir").read_text()
    )
    value = int(edges[0][1] == "fall")
    pwl = [f"0 {dc * value}"]
    for time, edge in edges:
        assert value == int(edge == "fall")
        rise = float(ramp[1]) - 4 if not value else float(ramp[2]) - 24
        pwl.extend([f"{time}n {dc * value}", f"{time + rise}n {dc * (1 - value)}"])
        value = 1 - value
    sub = sub.replace(
        "Edata a gcore vcore gcore 1", "Vdata a gcore PWL(" + " ".join(pwl) + ")"
    )
    assert read(MODELS / "bonds.json")["positions"][52] == ["bidir[40].pad", "bi_24t"]
    b = read(d / "bonds.json")
    profile = params["profile"]
    matrix, r = extended(b, profile)
    lines = [
        sub,
        "Xo8 vcore vp53 vn53 rx8 pad8 gcore land8 ready_cg vcore out8",
        "Vreturn cobU102_56 ready_cg 0",
        f"Rready land8 bw53 {r}",
        f"Lready bw53 pad8 {matrix[-1, -1]}n",
        ".save v(rx8) v(pad8) i(Lready) i(Vreturn)",
    ]
    for k, p in enumerate(b["pins"]):
        lines.append(
            f"Kready{k} Lbw{p} Lready {matrix[k, -1] / np.sqrt(matrix[k, k] * matrix[-1, -1]):.15g}"
        )
    (d / "ready.inc").write_text("\n".join(lines) + "\n")
    write(d / "ready.json", {"L_nH": matrix.tolist(), "R_ohm": r, "events": edges})
    deck = (d / "deck.cir").read_text()
    deck, n = re.subn(r"(?m)^Cin[PND]53 .*\n", "", deck)
    assert n == 3
    deck = deck.replace(
        '.include "inputs.inc"', '.include "inputs.inc"\n.include "ready.inc"'
    )
    (d / "deck.cir").write_text(deck)


def extended(b, profile):
    # All 50 currents point from finger to die. Reuse the full authenticated
    # 49-wire matrix, and require its recalculation to agree to 0.002 nH.
    bg = ir.bond_geometry
    pos = b["pins"] + [53]
    fixture = read(MODELS / "bonds.json")
    pins = read(ROOT / COB)["boards"]["run-2"]["interface"]["die"]["pads"]
    ws = []
    cells = (LAYOUT / "chip_top.def").read_text().replace(chr(92), "")
    place = {
        n: (int(x) / 2000, int(y) / 2000, o)
        for n, x, y, o in re.findall(
            r"- (\S+) gf180mcu_ocd_io__\w+ \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+) ;",
            cells,
        )
    }
    for num in pos:
        x, y, o = place[fixture["positions"][num - 1][0]]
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
    assert np.allclose(ws[:16], fixture["pairs"][:16])
    mat = bg.calculate(ws, *bg.PROFILE[profile], 112)
    sign = np.repeat([1.0, -1.0], 25)
    mat *= np.outer(sign, sign)
    ref = np.array(b[profile]["L_nH"])
    assert np.max(np.abs(mat[:49, :49] - ref)) < 0.002
    mat[:49, :49] = ref
    assert np.linalg.eigvalsh(mat).min() > 0
    ratio = np.array(b[profile]["R85_ohm"][:16]) / np.array(
        fixture[profile]["R85_ohm"][:16]
    )
    assert np.ptp(ratio) < 1e-6
    r = float(ratio.mean() * fixture[profile]["R85_ohm"][fixture["pins"].index(53)])
    return mat, r


def leading_cycle(case, meta, events):
    """Prepend the immediately preceding read cycle on a stalled Q8 burst."""
    import tempfile

    from core import power_activity as act

    assert case == TRACE
    path = BASE / case / "busy.vcd"
    first = meta["high_activity"]["first_cycle_zero_based"]
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        dest = Path(tmp)
        act.high_activity(
            path.read_bytes(), dest, meta["duration_ps"] // 40000, first - 1
        )
        old = dest / "high-activity.vcd"
        assert (
            next(iter(act.sram_commands(old)))
            == tuple(meta["sram_commands"][1])
            == (0, "read")
        )
        enabled = act.measure_clocks(old)["enable"]
        after = act.measure_clocks(BASE / case / "high-activity.vcd")["enable"]
        for block in enabled:
            for edge in range(len(enabled[block])):
                assert enabled[block][edge][0] == after[block][edge][1]
    start = (first - 1) * 40000 + 18000
    previous = None
    prior = []
    for a, b, c in re.findall(
        rb"(?m)^(?:#(\d+)|b([01zx]+) &|([01])')$", path.read_bytes()
    ):
        if a:
            t = int(a) - start
            if t >= 40000:
                break
        elif b:
            if t >= 0:
                assert previous and len(previous) == len(b) == 46
                for bit, (old, new) in enumerate(zip(previous[::-1], b[::-1])):
                    if old == new:
                        continue
                    assert {old, new} == {48, 49} and (
                        (bit < 32 and t == 23000) or (bit == 40 and t == 2000)
                    )
                    prior.append(
                        (
                            t * 0.001 + 10,
                            bit if bit < 32 else 33,
                            "rise" if new == 49 else "fall",
                        )
                    )
            previous = b
        elif t >= 0:
            prior.append((t * 0.001 + 10, 32, "rise" if c == b"1" else "fall"))
    assert sorted(prior) == sorted(
        (t - 120, b, e) for t, b, e in events if 120 <= t < 160
    )
    return prior + [(t + 40, b, e) for t, b, e in events]


def static_high(case, meta):
    # Check the level throughout the VCD. The 8-bit return bus never changes
    # here. Exclude READY from this estimate when the PEX model drives it.
    first = meta["high_activity"]["first_cycle_zero_based"] * 40000 + 18000
    payload = (BASE / case / "busy.vcd").read_bytes()
    last = None
    values = set()
    ready = set()
    for stamp, bus in re.findall(rb"(?m)^(?:#(\d+)|b([01zx]+) &)$", payload):
        if stamp:
            now = int(stamp)
            if now >= first + 200000:
                break
            continue
        if now >= first:
            for data in (last, bus):
                assert data and len(data) == 46
                values.add(int(data[-40:-32], 2))
                ready.add(data[-41])
        last = bus
    # The selected write window can also have a toggling READY when
    # reads run concurrently. The extracted driver models toggling outputs.
    assert values == {0x52} and ready and ready <= {48, 49}
    idx = [1, 4, 6] + ([8] if ready == {49} else [])
    b = read(MODELS / "bonds.json")
    deck = (MODELS / "deck.cir").read_text()
    for k in idx:
        assert b["positions"][44 + k][0] == f"bidir[{32 + k}].pad"
        assert f"Xo{k} vcore vp{45 + k} vn{45 + k} " in deck
        lines = deck.split(f".subckt out{k} ")[1].split(f".ends out{k}")[0]
        assert re.search(r"(?m)^Rbias \S+ 0 10k$", lines)
    return [45 + k for k in idx]


def arrival_offsets(case, leaf):
    """Use the early TT rising and falling arrivals at the driver of READY.A."""
    nl = (LAYOUT / "chip_top.pnl.v").read_text()
    net = re.search(r"\\bidir\[40\]\.pad\s+\(\.A\((\w+)\)", nl)[1]
    driver = re.findall(r"(?m)^ \w+ (\w+) \([^;]+?\.Y\(" + net + r"\)[^;]*;", nl)
    assert len(driver) == 1
    text = (BASE / case / "busy-edges.log").read_text()
    arrive = re.search(
        r"PIN " + driver[0] + r"/Y\n\(link \^\) r ([\d.]+):[\d.]+ f ([\d.]+):", text
    )
    assert arrive
    return {"rise": float(arrive[1]) - leaf, "fall": float(arrive[2]) - leaf}


def prepare(
    wd,
    case,
    name,
    dc=3.285,
    aligned=False,
    stop=200,
    index=2,
    step=8,
    measured=False,
    lead=False,
    minbreak=0.5,
    tracked=False,
    abstol_pa=10,
    fixture=None,
):
    if fixture:
        dc = rail_fixture.VOLTAGE[fixture]
    high = fixture == "short-high" or dc == 3.442
    ideal = high and not fixture
    closed, mesh, a = model(case)
    leaf = ir.power_edges._arrivals((BASE / case / "busy-edges.log").read_text())[1]
    launch = "aligned" if aligned else "fast-min" if high else "slow-min"
    profile = "center" if high else "high"
    scale = 1.04303 if ideal else dc / 3.285
    header = read(wd.BASE / "launch.json")
    offsets = [-4.0] * 32 if aligned else header["offsets_ns"][launch]
    lines, b, channels = wd.build(
        offsets, RISE_NS - leaf, matched=aligned, profile=profile
    )
    events = current_events(case)
    assert all(
        (10 + 40 * k, 32, "rise") in events and (33 + 40 * k, 32, "fall") in events
        for k in range(5)
    )
    assert all(0 <= e[1] <= 33 for e in events)
    # A stalled transfer can hold every bit stable. quiet_data verifies
    # each held level against the captured bus for the whole window.
    assert any(e[1] < 32 for e in events) or (case in PRIMARY_CAPTURE and case != Q2_PAIR)
    if lead:
        events = leading_cycle(case, a, events)
    lines = receiver_lines(
        wd, channels, events, lines, offsets, leaf, aligned, quiet_data(case, events)
    )
    source = W / "source" / name
    source.mkdir(parents=True)
    q = loads(case, index, 5, mesh) * scale
    assert write_grid.prepare(source, mesh, q)["stop_ns"] == 200
    write(source / "channels.json", channels)
    write(source / "events.json", events)
    wf.deck(
        source,
        dc,
        b,
        lines,
        [r["load_pf"] for r in channels],
        200,
        8,
        0.5,
        profile=profile,
    )
    solver = digest(Path(shutil.which("ngspice")))
    p = {
        "params": {"dc": dc, "stop": 200},
        "index": index,
        "pre_ns": 0.0,
        "profile": profile,
        "scale": scale,
        "launch": launch,
        "offsets_ns": offsets,
        "matched": aligned,
        "leaf_ns": leaf,
        "first_rise_ns": RISE_NS,
        "simulator_sha256": solver,
        "step_ps": 8,
        "minbreak_ps": 0.5,
        "klu": True,
        "seed": True,
        "fpga": header["sha256"],
        "capture": a["high_activity"],
        "netlist_sha256": a["netlist_sha256"],
        "def_sha256": digest(LAYOUT / "chip_top.def"),
        "vcd_sha256": a["vcd_sha256"],
        "window": case,
        "files": {f.name: digest(f) for f in source.iterdir() if f.is_file()},
    }
    write(source / "params.json", p)
    args = argparse.Namespace(
        name=name,
        source=name,
        dc=dc,
        step=step,
        stop=stop,
        metal="cu" if high else "au2",
        upstream=rail_fixture.SHORT if fixture else ("ideal" if ideal else "stress"),
        trim=50.0 if ideal else 0.0,
        seed=None,
        seed_all=False,
        wave=None,
        report=False,
    )
    if measured:
        args.wave = measured_wave(case, name, mesh, index, scale)
    with rail_fixture.feed(args.upstream):
        d = closed.prepare(args)
    p = read(d / "params.json")
    if lead:
        q = np.load(d / "load.npz")["values"]
        assert stop == 200 and np.array_equal(q[8000:16000], q[24000:32000])
        q = np.vstack([q[8000:16000], q])
        np.savez_compressed(d / "load.npz", values=q)
        assert write_grid.prepare(d, mesh, q)["stop_ns"] == 240
        p["params"]["stop"] = 240
        p["preamble_ns"] = 40
        deck = (d / "deck.cir").read_text()
        (d / "deck.cir").write_text(deck.replace(f"p {stop}n 0", "p 240n 0"))
    if tracked:
        p["idle_pins"] = static_high(case, a)
        if any(j == 33 for _, j, _ in events):
            offsets = arrival_offsets(case, leaf)
            p["ready_early_ns"] = offsets
            assert all((stamp - 10) % 40 == 2 for stamp, j, _ in events if j == 33)
            events = [
                (stamp - 2 + offsets[edge] if j == 33 else stamp, j, edge)
                for stamp, j, edge in events
            ]
    ready(d, events, p)
    text = (d / "deck.cir").read_text()
    if tracked:
        # DC upper estimate for each idle high output through nominal 10k to
        # motherboard reference. The other static pads retain their AC proxy.
        idle = "".join(f"Rquiet{i} vp{i} 0 9900\n" for i in p["idle_pins"])
        text = text.replace(".options klu", idle + ".options klu")
    if abstol_pa != 10:
        assert abstol_pa == 100 and text.count("abstol=1e-11") == 1
        text = text.replace("abstol=1e-11", "abstol=1e-10")
        p["abstol_pA"] = abstol_pa
    if minbreak != 0.5:
        assert text.count(".options minbreak=0.5p") == 1
        text = text.replace(".options minbreak=0.5p", f".options minbreak={minbreak}p")
        p["minbreak_ps"] = minbreak
    if fixture:
        text = rail_fixture.deck(text, dc)
        p["fixture"] = fixture
    if not ideal:
        hint = (
            ".nodeset "
            + " ".join(
                f"v({n})={dc}" for n in ("upC201c", "upC201r", "upC202c", "upC202r")
            )
            + "\n"
        )
        text = text.replace(".options klu", hint + ".options klu")

    for ch in channels[:-1]:
        if ch.get("held") == 0 or (
            "held" not in ch and ch["pad_targets_ns"][0][1] == "rise"
        ):
            site = ch["site"]
            text = re.sub(rf"(?m)^\.nodeset v\(xin{site}\..*\n", "", text)
            text = text.replace(f".nodeset v(y{site})={dc}", f".nodeset v(y{site})=0")
    (d / "deck.cir").write_text(text)
    p["files"] = {
        f.name: digest(f)
        for f in d.iterdir()
        if f.is_file() and f.name != "params.json"
    }
    write(d / "params.json", p)
    return d


def measured_wave(case, name, mesh, index, scale):
    """Compare byte waveform sensitivity. Replace activated writes only."""
    assert index == 2
    wavefile = W / "sram-wave.npz"
    z = np.load(wavefile)
    report = read(BASE / case / "transient-ir-report.json")
    timing = report["timing"]["banks"][1]["min_ns"]
    profile = report["transient_cases"][index]["profile"]
    t = np.arange(8000) * 0.005
    # Reconstruct the original arrival and waveform before transferring the
    # measured bytes to this clock tree. Preserve charge including idle once.
    prev = -1.24433565
    ref = ir.sram_current(profile, t, prev, "write")
    assert np.allclose(np.tile(ref, 5), z["old_A"], atol=1e-14, rtol=0)
    fresh = ir.sram_current(profile, t, timing, "write")
    q = loads(case, index, 5, mesh)
    active = 0
    for cycle, (bank, op) in enumerate(report["sram_commands"]):
        if bank != 1 or op != "write":
            continue
        sl = slice(cycle * 8000, (cycle + 1) * 8000)
        assert np.allclose(q[sl, 7:11], fresh[:, None], atol=1e-14, rtol=0)
        waveform = z["new_A"][sl]
        moved = np.interp(t - (timing - prev), t, waveform, period=40)
        assert abs(moved.sum() - waveform.sum()) < 1e-9
        q[sl, 7:11] = moved[:, None]
        active += 1
    assert active > 0
    wave = name + ".npz"
    np.savez_compressed(
        W / wave,
        values=q * scale,
        source=name,
        valid_ns=200,
        digest=digest(wavefile),
        writes=active,
        arrival_shift_ns=timing - prev,
    )
    return wave


def inspect_bus(t, v, channels):
    """Test each real transition and level at each incoming clock sample."""
    feed = v["vcore"] - v["gcore"]
    assert feed.min() > 0
    rows = []
    for row in channels:
        site = row["site"]
        a = v[f"p{site}"]
        y = (v[f"y{site}"] - v["gcore"]) / feed
        targets = row["pad_targets_ns"]
        if targets:
            pin_ok, mid = wf.check_edges(t, a, targets, [1.65])
            ok, cross = wf.check_edges(t, y, targets, [0.3, 0.5, 0.7])
        else:
            mid, cross = [], []
            pin_ok = bool(a.min() > 1.65 if row["held"] else a.max() < 1.65)
            ok = bool(y.min() > 0.7 if row["held"] else y.max() < 0.3)
        rows.append(
            {
                "site": site,
                "signal": row["signal"],
                "receiver_ok": ok,
                "pad_midpoint_ok": pin_ok,
                "pad_ns": mid,
                "receiver_ns": cross,
                "under_V": max(0.0, float((v[f"vn{site}"] - a).max())),
                "over_V": max(0.0, float((a - v[f"vp{site}"]).max())),
            }
        )
    assert len(rows) == 33 and rows[-1]["site"] == 1
    good = all(r["receiver_ok"] for r in rows)
    rising = rows[-1]["receiver_ns"][::2]
    margin = 40
    if good:
        assert len(rising) == len(channels[-1]["pad_targets_ns"]) // 2
        for c, r in zip(channels[:-1], rows[:-1], strict=True):
            y = (v[f"y{r['site']}"] - v["gcore"]) / feed
            intended = c["pad_targets_ns"]
            if not intended:  # Already checked over the entire waveform.
                continue
            for ts, logic in zip(rising, np.interp(rising, t, y), strict=True):
                want = int(intended[0][1] == "fall")
                for tm, edge in intended:
                    if tm < ts:
                        want = int(edge == "rise")
                good &= bool(logic > 0.7 if want else logic < 0.3)
                margin = min(margin, min(abs(stamp - ts) for stamp in r["receiver_ns"]))
    bus = {
        "receiver_logic": bool(good),
        "receiver_midpoint_clearance_ns": float(margin),
        "pad_crossings": all(r["pad_midpoint_ok"] for r in rows),
        "input_limits": all(max(r["under_V"], r["over_V"]) <= 0.3 for r in rows),
        "max_under_V": max(r["under_V"] for r in rows),
        "max_over_V": max(r["over_V"] for r in rows),
    }
    return bus, rows


def add_ready_replay(w, d, step):
    import linear
    from readback import raw_read

    # Carry the extra output wire, its mutual voltage and measured return
    # into the independent replay alongside the authenticated 49 currents.
    orig = linear.bonds
    ready = read(d / "ready.json")
    mat, r = extended(read(d / "bonds.json"), w.profile)
    assert np.array_equal(mat, np.array(ready["L_nH"])) and r == ready["R_ohm"]

    def add(b, profile, key):
        data = orig(b, profile, key)
        data[profile]["L_nH"] = ready["L_nH"]
        data[profile]["R85_ohm"].append(ready["R_ohm"])
        data["returns"].append(56)
        return data

    linear.bonds = add
    t, v = raw_read(d)
    ts = np.arange(w.length) * step * 0.001
    w.wire = np.column_stack((w.wire, np.interp(ts, t, v["i(lready)"])))
    w.gnd = np.column_stack((w.gnd, np.interp(ts, t, v["i(vreturn)"])))
    targets = [e for e in ready["events"] if e[0] < t[-1] - 6]
    ok, crossings = wf.check_edges(t, v["rx8"], targets, [1.65])
    write(
        d / "output.json",
        {
            "ready_ok": ok,
            "edges_ns": crossings,
            "min_V": float(min(v["rx8"])),
            "max_V": float(max(v["rx8"])),
        },
    )
    return ok


def simulate(d, mode, dc_seed=None):
    """Reject bad DC solutions before committing to a long transient."""
    import subprocess

    import checkop

    p = read(d / "params.json")
    for name, h in p["files"].items():
        assert h == digest(d / name)
    assert p["simulator_sha256"] == digest(Path(shutil.which("ngspice")))
    deck = (d / "deck.cir").read_text()
    assert not (d / "log").exists() and not (d / "signals.raw").exists()
    default = "rshunt=1e11 gmin=1e-11"
    assert deck.count(default) == 1
    if mode == "source":
        assert p["case_args"]["upstream"] == rail_fixture.SHORT
        deck = rail_fixture.source_start(deck, p["case_args"]["dc"], dc_seed)
        p["startup"] = "source"
        p["dc_seed_sha256"] = digest(dc_seed) if dc_seed else None
    history = []
    # Changes to these convergence aids are logged. The independent 1.25 ps
    # replay includes no extra shunts and must reproduce both core extrema.
    settings = [(11, 11), (10, 10), (11, 10), (10, 11), (12, 12), (9, 9)]
    if mode == "conditioned":
        settings[:3] = [(10, 10), (11, 10), (11, 11)]
    elif mode == "mixed":
        settings[:3] = [(11, 10), (11, 11), (10, 10)]
    elif mode == "alternate":
        settings.insert(0, settings.pop(3))
    for exp, diode in settings:
        assert shutil.disk_usage(OUT).free > 40 * (1 << 30)
        active = deck.replace(default, f"rshunt=1e{exp} gmin=1e-{diode}")
        (d / "deck.cir").write_text(active)
        p["files"]["deck.cir"] = digest(d / "deck.cir")
        p["shunt_S"] = 10.0 ** (-exp)
        p["gmin_S"] = 10.0 ** (-diode)
        p["dc_retries"] = history
        write(d / "params.json", p)
        print(
            f"{d.name} starting ngspice, shunt 1e-{exp} S, diode 1e-{diode} S",
            flush=True,
        )
        with (
            (d / "log").open("x") as log,
            subprocess.Popen(
                ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
                cwd=d,
                stdout=log,
                stderr=subprocess.STDOUT,
            ) as process,
        ):
            valid = False
            while True:
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    text = (d / "log").read_text()
                    if "Reference value" not in text:
                        # A long transient-assisted bias solve can leave the bypass
                        # capacitors charging. Retry source stepping first.
                        if mode == "source" and "Transient op started" in text:
                            process.terminate()
                            print("Retrying failed source stepping", flush=True)
                            break
                        continue
                    if p["case_args"]["upstream"] != "ideal":
                        op = rail_fixture.check_dc(
                            d, checkop.check(d), p["case_args"]["upstream"]
                        )
                        assert op
                        if not op["pass_dc"]:
                            process.terminate()
                            print("Rejected capacitor bias", op, flush=True)
                            break
                    print("Valid initial bias, advancing transient", flush=True)
                    valid = True
                    process.wait()
                break
        text = (d / "log").read_text()
        if valid:
            if (
                process.returncode
                or "aborted" in text.lower()
                or not (d / "signals.raw").exists()
            ):
                raise RuntimeError(f"Transient failed, inspect {d / 'log'}")
            return
        if (d / "signals.raw").exists() or (
            "Initial Transient Solution" not in text
            and "operating point" not in text
            and not (mode == "source" and "Transient op started" in text)
        ):
            raise RuntimeError(f"Unexpected ngspice error, inspect {d / 'log'}")
        history.append(
            {
                "shunt_S": p["shunt_S"],
                "gmin_S": p["gmin_S"],
                "log_sha256": digest(d / "log"),
            }
        )
        (d / "log").rename(d / f"dc-failed-{exp}-{diode}.log")
    raise RuntimeError(f"No valid initial bias at {d}")


def check(d, replay_feed=rail_fixture.feed):
    import checkop

    p = read(d / "params.json")
    assert p["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert p["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    closed, mesh, _ = model(p["window"])
    import linear

    result = closed.report(d)
    assert result["probes"] == len(mesh["xy"])
    a = result["args"]
    if a["upstream"] != "ideal":
        op = rail_fixture.check_dc(d, checkop.check(d), p["case_args"]["upstream"])
        write(d / "op.json", op)
        assert op and op["pass_dc"], op
    if a["stop"] == 200:
        rows = read(d / "receivers.json")
        n = sum(len(x["receiver_ns"]) for x in rows)
        events = read(d / "events.json")
        assert n == sum(bit != 33 for _, bit, _ in events), n

    # Refine the independent grid integration once if the extrema disagree.
    # Preserve the coarser result and the same acceptance limit on the final pass.
    for step in (1.25, 0.625):
        w = linear.Replay(a["source"], step=step, stop=p["params"]["stop"], observed=d)
        # add_ready_replay adds one bond. Scope it to this integration.
        with patch.object(linear, "bonds", linear.bonds), replay_feed(a["upstream"]):
            ready_ok = not (d / "ready.json").exists() or add_ready_replay(w, d, step)
            rc = w.solve(metal=a["metal"], upstream=a["upstream"], trim=a["trim"])
        rc["error_mV"] = 1e3 * max(
            abs(rc[k] - result["core"][k]) for k in ("min_V", "max_V")
        )
        rc["ready_ok"] = bool(ready_ok)
        print("replay", rc, flush=True)
        assert rc["residual"] < 1e-7 and ready_ok
        if rc["error_mV"] < 0.35 or step == 0.625:
            break
        write(d / "coarse-check.json", rc)
        del w
    write(d / "check.json", rc)
    assert rc["residual"] < 1e-7 and rc["error_mV"] < 0.35
    assert (
        ready_ok
        and result["passes_current_check"]
        and result["bus_ok"]
        and result["io_ok"]
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("name")
    cli.add_argument(
        "--case", default=TRACE, choices=(TRACE, WRITE, DENSE, DUAL, Q2_PAIR)
    )
    cli.add_argument("--aligned", action="store_true")
    voltage = cli.add_mutually_exclusive_group()
    voltage.add_argument("--dc", type=float, default=3.285)
    voltage.add_argument("--fixture", choices=tuple(rail_fixture.VOLTAGE))
    cli.add_argument("--stop", type=int, default=200)
    cli.add_argument("--index", type=int, default=2)
    cli.add_argument("--step", type=float, default=8)
    cli.add_argument("--tracked", action="store_true")
    cli.add_argument("--abstol-pa", type=int, default=10, choices=(10, 100))
    cli.add_argument("--minbreak", type=float, default=0.5, choices=(0.5, 0.75))
    cli.add_argument("--lead", action="store_true")
    cli.add_argument("--measured", action="store_true")
    cli.add_argument(
        "--bias",
        choices=("default", "conditioned", "mixed", "alternate", "source"),
        default="default",
    )
    cli.add_argument(
        "--dc-seed",
        type=Path,
        help="Optional V2 low operating point log for --bias source",
    )
    cli.add_argument("--report", action="store_true")
    cli.add_argument("--prepare", action="store_true")
    args = cli.parse_args()
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.name)
        or not 3.2 <= args.dc <= 3.442
    ):
        cli.error("Expected a simple experiment name and a valid supply voltage")
    if args.bias == "source" and not args.fixture:
        cli.error("--bias source needs a short fixture")
    if args.dc_seed and args.bias != "source":
        cli.error("--dc-seed needs --bias source")
    wd = calibration()
    if not args.report:
        d = prepare(
            wd,
            args.case,
            args.name,
            args.dc,
            args.aligned,
            args.stop,
            args.index,
            args.step,
            args.measured,
            args.lead,
            args.minbreak,
            args.tracked,
            args.abstol_pa,
            args.fixture,
        )
        if args.prepare:
            raise SystemExit
        simulate(d, args.bias, args.dc_seed)
    else:
        d = W / "runs" / args.name
    check(d)
