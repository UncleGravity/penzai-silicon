"""Estimate register internal current omitted from the Rev 3 7-track Liberty.

Use TT extracted clock arrivals and median rise/fall ramps. Measure only the
unloaded register's own VDD, excluding upstream clock/data drive and the Q net.
Blend constant and alternating data by each register's observed toggle rate.
"""

import re
import subprocess
from collections import Counter
from pathlib import Path
from statistics import median

import numpy as np

CELL = "gf180mcu_as_sc_mcu7t3v3"


def terminals(layout, sinks, nodes):
    """Recover missing register ITerms from placed peers on this rail.

    PDNSim writes no current source for a flop whose Q stayed constant.
    Require one exact offset per master and orientation and a real mesh node.
    """
    pattern = rf"^\s*- (\S+) ({CELL}__dfxt[pn]_2) \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\S+) ;"
    placed = re.findall(pattern, (layout / "chip_top.def").read_text(), re.MULTILINE)
    by_id = {v: k for k, v in nodes.items() if k.startswith("ITermNode_Metal1_")}
    offsets = {}
    for name, cell, x, y, orient in placed:
        if name in sinks:
            a, b = by_id[sinks[name]].rsplit("_", 2)[1:]
            offset = (int(a) - int(x), int(b) - int(y))
            if offsets.setdefault((cell, orient), offset) != offset:
                raise ValueError(f"Ambiguous supply terminal for {name}")
    result = {}
    for name, cell, x, y, orient in placed:
        dx, dy = offsets[cell, orient]
        result[name] = nodes[f"ITermNode_Metal1_{int(x)+dx}_{int(y)+dy}"]
    if not result or len(set(result.values())) != len(placed):
        raise ValueError("Missing or duplicated register terminals")
    return result


def characterize(work, rise, fall, pdk: Path):
    lib = pdk / "libs.tech/ngspice"
    spice = pdk / f"libs.ref/{CELL}/spice/{CELL}.spice"
    lines = [
        "Register internal supply current",
        f'.include "{lib}/design.ngspice"',
        f'.lib "{lib}/sm141064.ngspice" typical',
        f'.include "{spice}"',
        ".temp 25",
        f"Vclk clk 0 pulse(0 3.3 {10-rise/2}n {rise}n {fall}n {23-(rise+fall)/2}n 40n)",
        "Vdata alt 0 pulse(0 3.3 16n 0.3n 0.3n 39.7n 80n)",
        "Vhigh high 0 3.3",
    ]
    labels = []
    for kind in "pn":
        for data in ("0", "high", "alt"):
            k = kind + data
            labels.append(k)
            lines += [f"V{k} v{k} 0 3.3", f"X{k} v{k} v{k} 0 0 clk {data} q{k} {CELL}__dfxt{kind}_2",
                      f"C{k} q{k} 0 0.001f"]
    probes = " ".join(f"i(v{k}) v(q{k})" for k in labels)
    lines += [".control", "set wr_singlescale", "set numdgt=12", "tran 5p 166n 80n",
              f"wrdata registers.dat {probes}", "quit", ".endc", ".end"]
    (work / "registers.spice").write_text("\n".join(lines) + "\n")
    # ngspice may exit successfully even after an aborted transient.
    (work / "registers.dat").unlink(missing_ok=True)
    with (work / "registers.log").open("w") as log:
        subprocess.run(["ngspice", "-b", "registers.spice"], cwd=work, stdout=log, stderr=subprocess.STDOUT, check=True)
    values = np.loadtxt(work / "registers.dat").T
    time = values[0] * 1e9
    if time[0] > 80.1 or time[-1] < 165 or not np.isfinite(values).all():
        raise ValueError("Incomplete register waveform")
    # Average the two settled cycles. Each 5 ps bin preserves the integrated charge.
    boundaries = np.arange(16001) * 0.005 + 80
    currents = {}
    for index, k in enumerate(labels):
        current, q = values[1 + index*2:3 + index*2]
        check = np.interp([96, 136] if k[0] == "p" else [119, 159], time, q)
        expected = {"0": [0, 0], "high": [3.3, 3.3], "alt": [0, 3.3] if k[0] == "p" else [3.3, 0]}
        if not np.allclose(check, expected[k[1:]], atol=0.1):
            raise ValueError(f"Unexpected {k} register states {check}")
        charge = np.r_[0, np.cumsum(-0.5 * (current[:-1] + current[1:]) * np.diff(time))]
        wave = np.diff(np.interp(boundaries, time, charge)) / 0.005
        currents[k] = wave.reshape(2, -1).mean(axis=0)
    return currents


def estimate(work, layout, step_ps, activity, pdk):
    netlist = (layout / "chip_top.pnl.v").read_text()
    kinds = {cell: kind for kind, cell in re.findall(CELL + r"__dfxt([pn])_2 \\?(\S+) ", netlist)}
    clocks = (work / "clock-arrivals/nom_tt_025C_3v30.log").read_text()
    times = {name: ((float(a) + float(b))/2, (float(c) + float(d))/2)
             for name, a, b, c, d in re.findall(
                 r"CLOCK (\S+)/CLK\n\s*\(link \^\) r ([\d.]+):([\d.]+) f \S+\n\s*\(link v\) r \S+ f ([\d.]+):([\d.]+)",
                 clocks) if name in kinds}
    slews = re.findall(r"^(\S+)/CLK \^ ([\d.]+):[\d.]+ v ([\d.]+):", clocks, re.MULTILINE)
    if not kinds or kinds.keys() != times.keys() or not kinds.keys() <= {r[0] for r in slews}:
        raise ValueError("Incomplete nominal register clock report")
    # The clock slew thresholds in the 7-track library are 30% and 70%.
    rise, fall = (median(float(r[i]) for r in slews if r[0] in kinds) / 0.4 for i in (1, 2))
    leaves = median(t[0] for t in times.values())
    waves = characterize(work, rise, fall, pdk)
    result = {"scope": __doc__, "cells": dict(Counter(kinds.values())), "ramp_ns": [rise, fall],
              "charge_fc": {k: float(w.mean()*40e6) for k, w in waves.items()}}
    currents = {}
    for window, trace in activity.items():
        homes, enable, toggles = trace["registers"], trace["enable"], trace["toggles"]
        if homes.keys() != kinds.keys():
            raise ValueError("Missing or extra register clock pin in VCD")
        # Model only actual gated pulses. Q activity is conditional on the
        # capturing edge. An idle clock cannot change its register output.
        hist = Counter()
        for name, kind in kinds.items():
            domain = homes[name]
            rate = sum(enable[domain][int(kind == "n")]) / 5
            if toggles[name] > rate + 1e-12:
                raise ValueError(f"More Q transitions than active clock edges on {name}")
            alt = toggles[name] / rate if rate else 0.
            for edge, arrival in enumerate(times[name]):
                offset = round((arrival - leaves - 23*edge) * 1000 / step_ps)
                hist[domain, kind, edge, offset, "alt"] += alt
                hist[domain, kind, edge, offset, "static"] += 1 - alt
        n = 40000 // step_ps
        phases = {d: np.zeros((2, n)) for d in enable}
        for (domain, kind, edge, offset, state), count in hist.items():
            raw = waves[kind + "alt"] if state == "alt" else (waves[kind + "0"] + waves[kind + "high"]) / 2
            # Boundary at 22 ns, between the SPICE rise at 10 ns and fall at 33 ns.
            phase = np.where((np.arange(len(raw)) >= 4400) == edge, raw, 0.0)
            phases[domain][edge] += np.roll(phase.reshape(n, -1).mean(axis=1), offset) * count
        currents[window] = {d: (np.asarray(enable[d]).T @ phase).ravel() for d, phase in phases.items()}
        mw = {d: float(wave.mean()*3300) for d, wave in currents[window].items()}
        result[window] = {"q_toggles_per_cycle": sum(toggles.values()), "internal_mw": sum(mw.values()),
                          "domain_mw": mw, "registers": dict(Counter(homes.values())),
                          "edge_fractions": enable}
    return result, currents
