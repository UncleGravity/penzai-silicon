# SPDX-License-Identifier: Apache-2.0
"""Check the Q4 return transition with nonlinear drivers and the shared supply."""

import argparse
import re
import shutil
import subprocess

import numpy as np
import rail_fixture
import supply
import write_grid
from core import BASE, LAYOUT, MODELS, OUT, digest, ir, read, write
from models import verify_models
from network import loads
from readback import raw_read
from return_window import events

CASE = "q4_tile256"
DC = 3.3868


def prepare(source, folder, mesh, q, step, common, voltage):
    """Replace the input burst in the matched upper-source deck with the actual return byte."""
    a = read(source / "params.json")
    assert a["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert a["case_args"]["dc"] == DC and a["case_args"]["upstream"] == "short-bypass"
    assert a["case_args"]["metal"] == "cu" and a["profile"] == "center"
    _, seq = events(CASE)
    assert seq == [(0, 0x203), (12, 0x200), (92, 0x2F2), (132, 0x204), (172, 0x200)]
    # FF/nominal RC pad input arrival overlap midpoints in ns. Coincident
    # crossings are an adversarial stimulus, not a sensitization proof.
    offsets = {
        "75046db1": (13.70589292, 94.044866685, 133.770655515, 173.023037795),
        "574ae33d": (13.3636567575, 93.8218350425, 133.5070211875, 172.7719748025),
    }
    arrival = dict(zip((12, 92, 132, 172), offsets[a["def_sha256"][:8]]))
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
    L = bg.calculate(pairs, *bg.PROFILE["center"], 112)
    sign = np.repeat([1.0, -1.0], 14)
    L *= np.outer(sign, sign)
    assert np.linalg.eigvalsh(L).min() > 0
    assert np.allclose(L[:-1, :-1], b["center"]["L_nH"])
    assert np.allclose(L[-1, :16], w["center"]["L_nH"][-1][:16])
    assert np.isclose(L[-1, -1], w["center"]["L_nH"][-1][-1])
    assert np.allclose(b["center"]["R85_ohm"][:16], w["center"]["R85_ohm"][:16])
    # Keep the actual clock transmission line, driver and receiver. The 32
    # zero data inputs use the same quiet-pad capacitance as the other pins.
    deck = (source / "deck.cir").read_text()
    inputs = (source / "inputs.inc").read_text()
    lines = [
        inputs[inputs.index(".subckt wdriver1 ") : inputs.index("Kbw1_0 ")],
        inputs[inputs.index("Xin1 ") :],
    ]
    template = re.findall(r"(?m)^Cin[PND]53 .*", deck)
    assert len(template) == 3
    for pin in w["pins"][16:-1]:
        lines.extend(re.sub(r"(?<=[PNDpn])53\b", str(pin), t) for t in template)
        deck = re.sub(rf"(?m)^\.nodeset v\(y{pin}\).*\n", "", deck)
        deck = deck.replace(f".save i(Lbw{pin})\n", "")
        deck = re.sub(rf"(?m)^\.nodeset v\(xin{pin}\..*\n", "", deck)
    body = (MODELS / "deck.cir").read_text()
    for j, pin in enumerate(b["pins"][16:]):
        i = 16 + j
        deck, n = re.subn(rf"(?m)^Cin[PND]{pin} .*\n", "", deck)
        assert n == 3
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
                if common:
                    when = arrival[when] - ramp / 2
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
            f"Rbw{pin} land{j} bw{pin} {b['center']['R85_ohm'][i]}",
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
    assert deck.count(f"Vsource buckavg 0 {DC}") == 1
    # Keep the original numerical starting hints. The operating point is solved again.
    deck = deck.replace(f"Vsource buckavg 0 {DC}", f"Vsource buckavg 0 {voltage}")
    deck = deck.replace(f"target {DC} V", f"target {voltage} V")
    (folder / "deck.cir").write_text(deck)
    write(
        folder / "params.json",
        {
            "params": {"stop": 200, "step": step},
            "deck_sha256": digest(folder / "deck.cir"),
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("upper")
    p.add_argument("--step", type=float, default=10.0)
    p.add_argument("--common", action="store_true")
    p.add_argument("--trim", action="store_true", help="Use 3.350 V + 0.5%% total")
    p.add_argument(
        "--review", action="store_true", help="Recheck a completed simulation"
    )
    a = p.parse_args()
    if not __debug__ or not 0 < a.step <= 12:
        p.error("Enable assertions and choose a maximum step of 12 ps or less")
    supply.calibration()
    verify_models()
    mesh, act, _ = supply.inputs(CASE)
    assert digest(BASE / CASE / "busy.vcd") == act["vcd_sha256"]
    source = OUT / "calibration/runs" / a.upper
    folder = OUT / f"return-high-{a.step:g}"
    if a.common:
        folder = OUT / f"return-common-{a.step:g}"
    voltage = 3.36675 if a.trim else DC
    if a.trim:
        folder = folder.with_name(folder.name + "-trim")
    q = loads(CASE, 2 if a.common else 0, 5, mesh) * (voltage / 3.285)
    if not a.review and folder.exists():
        p.error("Use a fresh directory for this layout and step")
    if not a.review:
        prepare(source, folder, mesh, q, a.step, a.common, voltage)
        with (folder / "log").open("w") as log:
            subprocess.run(
                ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
                cwd=folder,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    assert digest(folder / "deck.cir") == read(folder / "params.json")["deck_sha256"]
    deck = (folder / "deck.cir").read_text()
    assert f"Vsource buckavg 0 {voltage}\n" in deck
    assert f".tran {a.step}p 200n 0 {a.step}p" in deck
    dc = rail_fixture.check_dc(
        folder, {"pass_dc": True, "dc_mismatch_mV": {}}, rail_fixture.SHORT
    )
    assert dc["pass_dc"]
    t, v = raw_read(folder)
    assert abs(t[-1] - 200) < 1e-4
    proof = write_grid.recover(
        folder, mesh, q, t, v, read(MODELS / "bonds.json")["pins"][10:16]
    )
    assert proof["passes_current_check"]
    rail = np.array([v[f"vp{k}"] - v[f"vn{k}"] for k in range(1, 73)])
    site, peak = np.unravel_index(rail.argmax(), rail.shape)
    proof.update(
        upstream_V=voltage,
        common=a.common,
        index=2 if a.common else 0,
        step_ps=a.step,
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
    write(folder / "review.json", proof)
    print(proof["io_floor_V"], proof["io_peak_V"], proof["site"], proof["peak_ns"])


if __name__ == "__main__":
    main()
