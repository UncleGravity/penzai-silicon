# SPDX-License-Identifier: Apache-2.0
"""Check an isolated return window with nonlinear drivers and the package."""

import argparse
import re
import shutil
import subprocess
from itertools import pairwise

import numpy as np
import rail_fixture
import return_paths
import supply
import write_grid
from core import BASE, LAYOUT, MODELS, OUT, digest, ir, read, write
from models import verify_models
from network import loads
from readback import duration, raw_read
from return_window import centers, events, fast_log, split_bias

CASE = "q4_tile256"
DC = 3.3868


def prepare(source, folder, mesh, q, step, launch, voltage, case, io_dc=None, low=False):
    """Replace the input burst in the matched supply deck with the actual return byte."""
    a = read(source / "params.json")
    assert a["def_sha256"] == digest(LAYOUT / "chip_top.def")
    reference, profile, metal = (3.3332, "high", "au2") if low else (DC, "center", "cu")
    assert a["case_args"]["dc"] == reference and a["case_args"]["upstream"] == "short-bypass"
    assert a["case_args"]["metal"] == metal and a["profile"] == profile
    _, seq = events(case)
    # READY stays low. VALID and IRQ stay high throughout these windows.
    assert all(word >> 8 == 2 for _, word in seq)
    actual = return_paths.data_launch(case, seq, launch, fast_log) if launch in return_paths.MODES else {}
    arrival = {k: point[0] for k, point in actual.items()} if actual else centers(case, seq, launch)
    if case == CASE and a["def_sha256"][:8] in ("75046db1", "574ae33d"):
        assert seq == [(0, 0x203), (12, 0x200), (92, 0x2F2), (132, 0x204), (172, 0x200)]
    folder.mkdir()
    for file in source.glob("*.ngspice"):
        (folder / file.name).symlink_to(file.resolve())
    for file in ("bi_24t.spice", "in_s.spice"):
        shutil.copyfile(source / file, folder / file)
    assert write_grid.prepare(folder, mesh, q)["stop_ns"] == 200
    # Same 16 supply wires, 11 return terminals and the routed clock.
    b = read(MODELS / "bonds.json")
    w = read(source / "bonds.json")
    pins = b["pins"] + [1]
    assert pins[:16] == w["pins"][:16] and pins[16:] == list(range(45, 55)) + [58, 1]
    bg = ir.bond_geometry
    pairs = np.array(b["pairs"] + [[[-3.55, 3.25], [-1.4835, 1.2075]]])
    L = bg.calculate(pairs, *bg.PROFILE[profile], 112)
    sign = np.repeat([1.0, -1.0], 14)
    L *= np.outer(sign, sign)
    assert np.linalg.eigvalsh(L).min() > 0
    assert np.allclose(L[:-1, :-1], b[profile]["L_nH"])
    assert np.allclose(L[-1, :16], w[profile]["L_nH"][-1][:16])
    assert np.isclose(L[-1, -1], w[profile]["L_nH"][-1][-1])
    # Match the selected 85 °C wire material on all 11 outputs.
    ratio = np.asarray(w[profile]["R85_ohm"][:16]) / b[profile]["R85_ohm"][:16]
    assert np.allclose(ratio, ratio[0])
    assert w[profile]["R85_ohm"] == read(supply.OVERLAY / f"bonds/{metal}.json")[profile]["R85_ohm"]
    # Keep the actual clock transmission line, driver and receiver. The 32
    # held data inputs use the same quiet-pad capacitance as the other pins.
    deck = (source / "deck.cir").read_text()
    if io_dc is not None:
        # Use the original source-start hints and 10 pS convergence aids.
        # A write-only DC retry may have increased these to 100 pS.
        if "noopiter gminsteps=0" not in deck:
            deck = rail_fixture.source_start(deck, reference)
        deck, n = re.subn(
            r"rshunt=1e(?:9|10|11|12) gmin=1e-(?:9|10|11|12)\b",
            "rshunt=1e11 gmin=1e-11",
            deck,
        )
        assert n == 1
    # The write replay either terminated READY with quiet capacitance or
    # added its switched driver. The return replay drives pin 53 itself.
    assert "Rquiet" not in deck
    deck, switched = re.subn(r'(?m)^\.include "ready\.inc"\n', "", deck)
    assert switched <= 1 and "ready.inc" not in deck
    inputs = (source / "inputs.inc").read_text()
    lines = [
        inputs[inputs.index(".subckt wdriver1 ") : inputs.index("Kbw1_0 ")],
        inputs[inputs.index("Xin1 ") :],
    ]
    # Match write_feedback.package's authenticated template for quiet pins.
    body = (MODELS / "deck.cir").read_text()
    template = re.findall(r"(?m)^Cin[PND]1 .*", body)
    assert len(template) == 3
    for pin in w["pins"][16:-1]:
        lines.extend(re.sub(r"(?<=[PNDpn])1\b", str(pin), t) for t in template)
        deck = re.sub(rf"(?m)^\.nodeset v\(y{pin}\).*\n", "", deck)
        deck = deck.replace(f".save i(Lbw{pin})\n", "")
        deck = re.sub(rf"(?m)^\.nodeset v\(xin{pin}\..*\n", "", deck)
    for j, pin in enumerate(b["pins"][16:]):
        i = 16 + j
        deck, n = re.subn(rf"(?m)^Cin[PND]{pin} .*\n", "", deck)
        assert n == (0 if switched and pin == 53 else 3)
        sub = body[body.index(f".subckt out{j} ") :].split(f".ends out{j}")[0]
        if j < 8:
            m = re.search(
                r"Vshape drive 0 PWL\(0 0 4.0n 0 ([\d.]+)n 1 44.0n 1 ([\d.]+)n 0\)", sub
            )
            state = (seq[0][1] >> j) & 1
            edges = [f"0 {state}"]
            for when, value in seq[1:]:
                next_state = (value >> j) & 1
                if next_state == state:
                    continue
                ramp = float(m[2]) - 44 if state else float(m[1]) - 4
                if actual:
                    ramp = actual[when, j][1]
                if arrival:
                    when = arrival[when, j] - ramp / 2
                edges += [f"{when}n {state}", f"{when + ramp}n {next_state}"]
                state = next_state
            if len(edges) == 1:
                edges.append(f"200n {state}")
            sub = sub.replace(m[0], "Vshape drive 0 PWL(" + " ".join(edges) + ")")
        else:
            sub, n = re.subn(
                r"Edata a gcore vcore gcore [01]",
                f"Edata a gcore vcore gcore {int(j != 8)}",
                sub,
            )
            assert n == 1
        lines += [
            sub,
            f".ends out{j}",
            re.search(rf"(?m)^Xo{j} .*", body)[0],
            f"Rbw{pin} land{j} bw{pin} {b[profile]['R85_ohm'][i] * ratio[0]}",
            f"Lbw{pin} bw{pin} pad{j} {L[i, i]}n",
            f".save v(rx{j}) v(pad{j})",
        ]
    for i in range(16, 28):
        for j in range(i):
            lines.append(
                f"Kret{i}_{j} Lbw{pins[i]} Lbw{pins[j]} {L[i, j] / np.sqrt(L[i, i] * L[j, j]):.15g}"
            )
    (folder / "inputs.inc").write_text("\n".join(lines) + "\n")
    deck, n = re.subn(r"(?m)^\.tran .*", f".tran {step}p 200n 0 {step}p", deck)
    assert n == 1
    assert deck.count(f"Vsource buckavg 0 {reference}") == 1
    # Keep the original numerical starting hints. The operating point is solved again.
    deck = deck.replace(f"Vsource buckavg 0 {reference}", f"Vsource buckavg 0 {voltage}")
    deck = deck.replace(f"target {reference} V", f"target {voltage} V")
    if io_dc is not None:
        from split_supply import feeds

        deck = feeds(deck, io_dc)
    (folder / "deck.cir").write_text(deck)
    write(
        folder / "params.json",
        {
            "params": {"stop": 200, "step": step},
            "deck_sha256": digest(folder / "deck.cir"),
            "inputs_sha256": digest(folder / "inputs.inc"),
            "def_sha256": a["def_sha256"],
            "trace_sha256": digest(BASE / case / "high-activity.vcd"),
            "case": case,
            "launch": launch,
            "centers_ns": [[t, bit, time] for (t, bit), time in arrival.items()],
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", help="Shared high or low write fixture directory name")
    p.add_argument("--low", action="store_true", help="Split sources at the low endpoint and high Au impedance")
    p.add_argument("--index", type=int, choices=range(4), help="Override the SRAM current profile")
    p.add_argument("--step", type=float, default=10.0)
    p.add_argument("--case", choices=(CASE, "q2_tile256_return", "q4_tile256_return", "q8-readback"), default=CASE)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--common", action="store_true")
    group.add_argument("--launch", choices=("vcd", "early", "mid", "ff-early", "ff-late", *return_paths.MODES), default="vcd")
    bias = p.add_mutually_exclusive_group()
    bias.add_argument("--split", action="store_true", help="3.44 V core and 3.30 V I/O at ±0.5%%")
    bias.add_argument("--trim", action="store_true", help="Use 3.350 V + 0.5%% total")
    p.add_argument(
        "--review", action="store_true", help="Recheck a completed simulation"
    )
    a = p.parse_args()
    if not __debug__ or not 0 < a.step <= 12:
        p.error("Enable assertions and choose a maximum step of 12 ps or less")
    if a.low and not a.split:
        p.error("Use --split with --low")
    supply.calibration()
    verify_models()
    case = a.case
    launch = "ff-common" if a.common else a.launch
    index = a.index if a.index is not None else (0 if launch == "vcd" else 2)
    mesh, act, _ = supply.inputs(case)
    assert digest(BASE / case / "busy.vcd") == act["vcd_sha256"]
    source = OUT / "calibration/runs" / a.source
    folder = OUT / f"return-high-{a.step:g}"
    if a.common:
        folder = OUT / f"return-common-{a.step:g}"
    if case != CASE or a.launch != "vcd":
        folder = OUT / f"return-{case}-{launch}-{a.step:g}"
    voltage = 3.36675 if a.trim else DC
    io_dc = None
    if a.split:
        voltage, io_dc = split_bias("short-low" if a.low else "short-high")
        folder = folder.with_name(folder.name + "-split")
    if a.low:
        folder = folder.with_name(folder.name + "-low")
    if a.index is not None:
        folder = folder.with_name(folder.name + f"-index{index}")
    if a.trim:
        folder = folder.with_name(folder.name + "-trim")
    q = loads(case, index, 5, mesh) * (voltage / 3.285)
    if not a.review and folder.exists():
        p.error("Use a fresh directory for this layout and step")
    if not a.review:
        prepare(source, folder, mesh, q, a.step, launch, voltage, case, io_dc, a.low)
        with (folder / "log").open("w") as log:
            subprocess.run(
                ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
                cwd=folder,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    meta = read(folder / "params.json")
    assert digest(folder / "deck.cir") == meta["deck_sha256"]
    if case != CASE or "inputs_sha256" in meta:
        assert meta["case"] == case and meta["launch"] == launch
        assert digest(folder / "inputs.inc") == meta["inputs_sha256"]
        assert digest(BASE / case / "high-activity.vcd") == meta["trace_sha256"]
        assert digest(LAYOUT / "chip_top.def") == meta["def_sha256"]
    deck = (folder / "deck.cir").read_text()
    assert f"Vsource buckavg 0 {voltage}\n" in deck
    assert f".tran {a.step}p 200n 0 {a.step}p" in deck
    import checkop

    dc = rail_fixture.check_dc(folder, checkop.check(folder), rail_fixture.SHORT)
    if a.split:
        from split_supply import check_both

        assert f"Viosource iobuckavg 0 {io_dc}\n" in deck
        dc = check_both(folder, dc, rail_fixture.SHORT)
    assert dc["pass_dc"]
    t, v = raw_read(folder)
    assert abs(t[-1] - 200) < 1e-4
    # Sanity-check settled remote levels before each falling edge.
    _, seq = events(case)
    for sample in range(32, 200, 40):
        expected = next(word for stamp, word in reversed(seq) if stamp <= sample) | 0x400
        for bit in range(11):
            level = np.interp(sample, t, v[f"rx{bit}"])
            assert level > 2 if expected >> bit & 1 else level < 0.8, (sample, bit, level)
    # Each remote output should cross each threshold exactly once per bit change.
    rx = np.array([v[f"rx{bit}"] for bit in range(11)])
    extra = []
    for bit, trace in enumerate(rx):
        expect = [int(t1 // 40) for (_, a0), (t1, a1) in pairwise(seq) if ((a0 ^ a1) >> bit) & 1]
        for threshold in (0.8, 1.5, 2.0):
            cycles = (t[np.flatnonzero(np.diff(trace >= threshold))] // 40).astype(int).tolist()
            if cycles != expect:
                extra.append([bit, threshold, expect, cycles])
    proof = write_grid.recover(
        folder, mesh, q, t, v, read(MODELS / "bonds.json")["pins"][10:16]
    )
    assert proof["passes_current_check"]
    rail = np.array([v[f"vp{k}"] - v[f"vn{k}"] for k in range(1, 73)])
    site, peak = np.unravel_index(rail.argmax(), rail.shape)
    rx_lo, t_lo = np.unravel_index(rx.argmin(), rx.shape)
    rx_hi, t_hi = np.unravel_index(rx.argmax(), rx.shape)
    proof.update(
        upstream_V=voltage,
        common=a.common,
        case=case,
        launch=launch,
        index=index,
        step_ps=a.step,
        rx_min_V=float(rx.min()),
        rx_max_V=float(rx.max()),
        rx_min_pin=int(rx_lo),
        rx_max_pin=int(rx_hi),
        rx_min_ns=float(t[t_lo]),
        rx_max_ns=float(t[t_hi]),
        # Report each load against board reference, separate from logic thresholds.
        rx_below_minus_0v3_ns=[float(duration(t, -trace, 0.3)) for trace in rx],
        rx_crossing_errors=extra,
        io_screen=bool(rail.min() >= 3 and rail.max() <= 3.63),
        dc=dc,
        raw_sha256=digest(folder / "signals.raw"),
        time_over_limit_ns=float(np.diff(t)[np.any(rail[:, 1:] > 3.630, axis=0)].sum()),
        io_peak_V=float(rail.max()),
        io_floor_V=float(rail.min()),
        site=int(site) + 1,
        peak_ns=float(t[peak]),
        vcd_sha256=act["vcd_sha256"],
        def_sha256=digest(LAYOUT / "chip_top.def"),
    )
    if a.split:
        proof["io_upstream_V"] = io_dc
    write(folder / "review.json", proof)
    print(proof["io_floor_V"], proof["io_peak_V"], proof["site"], proof["peak_ns"])


if __name__ == "__main__":
    main()
