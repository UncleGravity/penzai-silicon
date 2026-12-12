"""Incremental channel corrections at the ASIC pins, using ideal DC supplies."""

import re

from measure import command, save

EDGES = ("rise", "fall")
RC = ("min", "nom", "max")
PVT = {"ff": (-40, 3.6, "ff"), "ss": (125, 3.0, "ss"), "tt": (25, 3.3, "typical")}


def local_rails(pdk, path):
    # Drive DVDD, DVSS, VDD and VSS explicitly through the subcircuit ports.
    # Omit only bypass capacitors directly across an ideal voltage source.
    source = (pdk / "libs.ref/gf180mcu_ocd_io/spice/gf180mcu_ocd_io.spice").read_text()
    text = re.sub(r"(?m)^\.GLOBAL (?:DVDD|DVSS|VDD|VSS)$", "", source)
    text = re.sub(r"(?m)^XC\d+ (?:DVDD DVSS|VDD VSS) cap_nmos_06v0 .*$", "", text)
    path.write_text(text)
    return path


def ramp(name, node, rise, fall, v):
    # Match the retained 10–90% stimulus on a linear ramp.
    return f"V{name} {node} 0 PWL(0 0 4n 0 {4 + rise / 0.8}n {v} 24n {v} {24 + fall / 0.8}n 0 44n 0)"


def measure(work, pdk, lib, corner, v, lines, nodes, percentages):
    work.mkdir(parents=True)
    for path in (pdk / "libs.tech/ngspice").iterdir():
        (work / path.name).symlink_to(path)
    temp, _, model = PVT[corner]
    deck = ["Rev 3 incremental pad replay", '.include "design.ngspice"']
    deck.extend(f'.lib "sm141064.ngspice" {k}{model}' for k in ("", "diode_", "res_", "moscap_", "mimcap_"))
    deck.extend(
        [
            f'.include "{lib}"',
            f".temp {temp}",
            f"Vcore vcore 0 {v}",
            f"Vio vio 0 {v}",
            *lines,
            ".save " + " ".join(f"v({node})" for node in nodes),
            ".control",
            "set numdgt=12",
            "tran 10p 43n 0 10p",
        ]
    )
    names = {}
    for node in nodes:
        for edge in EDGES:
            for pct in percentages:
                key = f"{node}_{edge}_{pct}"
                names[key] = (node, edge, pct)
                deck.append(f"meas tran {key} when v({node})={v * pct / 100} {edge}=1")
    (work / "deck.cir").write_text("\n".join([*deck, "quit", ".endc", ".end", ""]))
    log = work / "sim.log"
    command(["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"], log, work)
    raw = log.read_text()
    points = {names[k]: float(val) * 1e9 for k, val in re.findall(r"(?m)^(\w+)\s*=\s*([-+.0-9eE]+)", raw) if k in names}
    if len(points) != len(names) or re.search("aborted|failed|error:", raw, re.IGNORECASE):
        raise ValueError(f"Incomplete ngspice measurements in {log}")
    return points


def forward_delta(case, work, pdk, lib, loads):
    t = case["task"]
    sig, corner, kind = t["signal"], t["corner"], t["kind"]
    work = work / "delta" / f"{sig}-{corner}"
    v = PVT[corner][1]
    sr, sf = [next(r["pad_slew_10_90_ns"] for r in case["result"]["rows"] if r["edge"] == edge) for edge in EDGES]
    model = {"clock": "in_s", "control": "in_c", "bi": "bi_24t"}[kind]
    pins = "0 0 vio 0 vcore 0 rx 0 0 0 vcore 0" if kind == "bi" else "vio 0 rx 0 0 vcore 0"
    caps = [t["load_pf"], *(loads[rc, corner][sig] for rc in RC)]
    deck = [ramp("in", "rx", sr, sf, v)]
    for i, cap in enumerate(caps):
        deck += [f"XP{i} {pins} y{i} gf180mcu_ocd_io__{model}", f"C{i} y{i} 0 {cap}p"]
    m = measure(work, pdk, lib, corner, v, deck, ["rx", "y0", "y1", "y2", "y3"], [10, 30, 50, 70, 90])
    result = {"signal": sig, "corner": corner, "loads": caps, "sr": sr, "sf": sf}
    for i, rc in enumerate(RC, 1):
        result[rc] = {}
        for edge in EDGES:
            y = f"y{i}"
            item = {"delta_ns": m[y, edge, 50] - m["y0", edge, 50]}
            for lo, hi in [(10, 90), (30, 70)]:
                item[f"y_slew_{lo}_{hi}_ns"] = (m[y, edge, hi] - m[y, edge, lo]) / (
                    m["y0", edge, hi] - m["y0", edge, lo]
                )
            result[rc][edge] = item
    save(work / "result.json", result)
    return (sig, corner), result


def return_delta(case, work, pdk, lib, loads, returns):
    t = case["task"]
    sig, corner, which = t["signal"], t["corner"], t["ramp"]
    work = work / "pexout" / t["id"]
    v, cap = t["voltage_v"], loads[corner][sig]
    old = [t["rise_slew_ns"], t["fall_slew_ns"]]
    bound = {"min": min, "max": max}[which]
    new = [bound(value for rc in RC for value in returns[rc, corner][sig][edge]) for edge in EDGES]
    deck = []
    for i, (sr, sf) in enumerate([old, new]):
        deck += [
            ramp(f"in{i}", f"a{i}", sr, sf, v),
            f"XP{i} a{i} 0 vio 0 0 vcore pad{i} 0 0 0 vcore 0 y{i} gf180mcu_ocd_io__bi_24t",
            f"C{i} pad{i} 0 {cap}p",
        ]
    m = measure(work, pdk, lib, corner, v, deck, ["a0", "a1", "pad0", "pad1"], [10, 50, 90])
    result = {"corner": corner, "signal": sig, "load": cap, "ramp": which, "old": old, "new": new}
    for edge in EDGES:
        d0, d1 = [m[f"pad{i}", edge, 50] - m[f"a{i}", edge, 50] for i in range(2)]
        result[edge] = {
            "old_d": d0,
            "new_d": d1,
            "delta_ns": d1 - d0,
            "slew": abs(m["pad1", edge, 90] - m["pad1", edge, 10]),
        }
    save(work / "result.json", result)
    return t["id"], result
