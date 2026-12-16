#!/usr/bin/env python3
"""Screen die supply voltage using the routed resistive mesh and coupled bonds.

Clock and logic pulse shapes are estimates normalized to gate-level activity.
SRAM currents use the archived FF85 ngspice traces at the routed clock skews.
The resistive response is linear. Source groups, local decoupling and the
spatial distribution of activity are reduced to ports. Check the paired
local supplies at every sampled time, including both edges.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

import bond_geometry
import numpy as np
from implement import DEFAULT_BUILD, routed_layout
from power_grid import power_activity, power_caps, power_edges, power_registers, power_timing
from power_grid.power_caps import CORE_X0, CORE_X1, CORE_Y0, CORE_Y1
from scipy import sparse
from scipy.sparse.linalg import splu

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
COB_DECK = Path(os.environ.get("POWER_OUT", ROOT / "build/verification/electrical/power/shohin")) / "models/deck.cir"
SRAM_PROFILES = (ROOT / "artifacts/studies/pdk-update-2026-11-28/power/west-ring-supply"
                 / "sram-column-bridges/clock-budget/shared-enables/voltage-replay/clocks/payload-reset")

# Order matches the CoB fingers for VDD and VSS. Use the actual center of
# the Metal5 land, 32 µm inward from the pad's outside edge, not a stripe tap.
AXES = ("west", "southeast", "north", "east", "northwest")
FINGERS = (71, 20, 41, 26, 61, 72, 19, 42, 25, 62)
N = len(AXES)
MACROS = slice(N, N + 16)

def die_feeds(layout):
    text = (layout / 'chip_top.def').read_text().replace(chr(92), "")
    units = int(re.search(r'UNITS DISTANCE MICRONS (\d+)', text)[1])
    out = {}
    for rail in ('vdd', 'vss'):
        pads = {}
        for i, u, v, o in re.findall(
            rf'- {rail}_pads\[(\d+)\].pad gf180mcu_ocd_io__{rail} \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+) ;', text
        ):
            dx, dy = dict(N=(37.5,32), FS=(37.5,318), FW=(32,37.5), W=(318,37.5))[o]
            pads[int(i)] = (int(u)/units + dx, int(v)/units + dy)
        if sorted(pads) != list(range(N)):
            raise ValueError(f"Expected {N} distinct {rail} pads: {pads}")
        out[rail.upper()] = [(name,*pads[i]) for i,name in enumerate(AXES)]
    return out

# 16 SRAM macro bounding boxes (x0, y0, w=300, h=500 um)
SRAM_W, SRAM_H = 300.0, 500.0
SRAM_BOXES = {
    0: [(562.0, 668.0), (883.3, 668.0), (1204.6, 668.0), (1525.9, 668.0)],
    1: [(2104.8, 668.0), (2426.1, 668.0), (2747.4, 668.0), (3068.7, 668.0)],
    2: [(562.0, 1347.19), (883.3, 1347.19), (1204.6, 1347.19), (1525.9, 1347.19)],
    3: [(2104.8, 1347.19), (2426.1, 1347.19), (2747.4, 1347.19), (3068.7, 1347.19)],
}


def export_power_grid(odb: Path, sdc: Path, spef: Path, cfg: dict, work: Path, vcd: Path) -> tuple[Path, Path, dict]:
    work.mkdir(parents=True, exist_ok=True)
    vdd_sp = work / "VDD-grid.spice"
    vss_sp = work / "VSS-grid.spice"
    sites = die_feeds(odb.parent)
    vdd_csv = work / "vdd5.csv"
    vdd_csv.write_text("\n".join(f"{x},{y},52,3.3" for _, x, y in sites["VDD"]) + "\n")
    vss_csv = work / "vss5.csv"
    vss_csv.write_text("\n".join(f"{x},{y},52,0.0" for _, x, y in sites["VSS"]) + "\n")

    key = "*_tt_025C_3v30"
    libs = [*cfg["CELL_LIBS"][key], *cfg["PAD_LIBS"][key]]
    for m in cfg["MACROS"].values():
        for lk, lv in m.get("lib", {}).items():
            if lk in ("*", key):
                libs.extend(lv)

    tcl = work / "export_pg.tcl"
    lines = [f"read_liberty {{{l}}}" for l in libs] + [
        f"read_db {{{odb}}}",
        f"read_spef {{{spef}}}",
        f"read_sdc {{{sdc}}}",
        f"read_vcd -scope matmul_chip_tb/chip {{{vcd}}}",
        "report_power -digits 8",
        "set_pdnsim_net_voltage -net VDD -voltage 3.3",
        "set_pdnsim_net_voltage -net VSS -voltage 0.0",
        f"analyze_power_grid -net VDD -vsrc {{{vdd_csv}}}",
        f"write_pg_spice -net VDD -vsrc {{{vdd_csv}}} {{{vdd_sp}}}",
        f"analyze_power_grid -net VSS -vsrc {{{vss_csv}}}",
        f"write_pg_spice -net VSS -vsrc {{{vss_csv}}} {{{vss_sp}}}",
    ]
    tcl.write_text("\n".join(lines) + "\n")
    log = work / "export_pg.log"
    with log.open("w") as fh:
        r = subprocess.run(["openroad", "-threads", "4", "-no_init", "-exit", str(tcl)],
                           cwd=work, stdout=fh, stderr=subprocess.STDOUT, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"export_pg failed. See {log}")
    txt = log.read_text(errors="replace")
    power = {}
    for row in txt.splitlines():
        fields = row.split()
        if fields and fields[0] == "Sequential" and float(fields[1]) != 0:
            raise ValueError("Sequential internal power is now modeled. Reconcile the register SPICE estimate.")
        if fields and fields[0] in {"Clock", "Sequential", "Combinational", "Macro", "Pad"}:
            power[fields[0]] = 1000 * float(fields[4])
    if len(power) != 5 or not re.search(r"Annotated [1-9]\d+ pin activities", txt):
        raise ValueError(f"Missing activity coverage or power measurements in {log}")
    return vdd_sp, vss_sp, power


class ExactPdnMesh:
    """Full uncoarsened OpenROAD SPICE mesh with exact multi-port Schur reduction."""

    def __init__(self, spice_path: Path, feeds: list[tuple[str, float, float]], r_scale: float, nx: int, ny: int,
                 layout: Path, tree: dict, caps: dict):
        coord_re = re.compile(r"(?:ITerm)?Node_(\w+)_(\d+)_(\d+)$")
        node_id: dict[str, int] = {}
        node_xy: list[tuple[float, float]] = []
        node_lay: list[str] = []
        u_list: list[int] = []
        v_list: list[int] = []
        g_list: list[float] = []
        vsrc_nodes: list[int] = []
        iterm_nodes: list[tuple[int, float]] = []

        def gid(s: str) -> int:
            idx = node_id.get(s)
            if idx is None:
                idx = len(node_xy)
                node_id[s] = idx
                m = coord_re.match(s)
                if m:
                    node_lay.append(m.group(1))
                    node_xy.append((int(m.group(2)) / 2000.0, int(m.group(3)) / 2000.0))
                else:
                    node_lay.append("")
                    node_xy.append((0.0, 0.0))
            return idx

        sink = None
        self.sinks = {}
        clock_nodes = {d: [] for d in sorted(tree["enable"])}
        logic_nodes = []
        with spice_path.open("r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if ln.startswith("* Sink for "):
                    sink = ln.split()[-1].rsplit("/", 1)[0]
                if not ln or ln[0] in ("*", ".", "+"):
                    continue
                ch = ln[0].upper()
                parts = ln.split()
                if ch == "R" and len(parts) >= 4:
                    rval = float(parts[3].split("=")[-1]) * r_scale
                    if rval > 0:
                        u, v = gid(parts[1]), gid(parts[2])
                        u_list.append(u)
                        v_list.append(v)
                        g_list.append(1.0 / rval)
                elif ch == "V" and len(parts) >= 4:
                    vsrc_nodes.append(gid(parts[1]))
                elif ch == "I" and len(parts) >= 4:
                    ival = abs(float(parts[-1].split("=")[-1]))
                    # The SRAMs have dedicated M4 ports and explicit current profiles.
                    if not sink:
                        raise ValueError(f"Unnamed current sink in {spice_path}")
                    # OpenROAD also assigns the entire dual-supply pad power to
                    # VDD. Do not redistribute core switching into the I/O ring.
                    if ival > 0 and ".scratchpad.banks" not in sink and not sink.endswith((".pad", "_pad")):
                        idx = gid(parts[1])
                        self.sinks[sink] = idx
                        iterm_nodes.append((idx, ival))
                        # The SPICE export escapes bus subscripts in CTS instance
                        # names. Match the VCD and STA naming used for clock energy.
                        clock_cell = sink.replace("\\", "")
                        if clock_cell in tree["cells"]:
                            clock_nodes[tree["cells"][clock_cell]].append((idx, ival))
                        else:
                            logic_nodes.append((idx, ival))
                    sink = None

        self.n = len(node_xy)
        self.xy = np.asarray(node_xy, dtype=float)
        self.lay = node_lay
        self.iterm_nodes = iterm_nodes

        rows = u_list + v_list + u_list + v_list
        cols = v_list + u_list + u_list + v_list
        vals = [-g for g in g_list] + [-g for g in g_list] + g_list + g_list
        self.G = sparse.coo_matrix((vals, (rows, cols)), shape=(self.n, self.n)).tocsc()

        # Assign Vsrc nodes to the physical bond lands
        feed_groups: list[list[int]] = [[] for _ in feeds]
        for idx in vsrc_nodes:
            x, y = self.xy[idx]
            fk = min(range(len(feeds)), key=lambda k: (x - feeds[k][1]) ** 2 + (y - feeds[k][2]) ** 2)
            if node_lay[idx] != "Metal5" or max(abs(x-feeds[fk][1]),abs(y-feeds[fk][2]))>30.001:
                raise ValueError(f"Source ({x}, {y}) is outside its bond opening")
            feed_groups[fk].append(idx)
        for fk in range(len(feeds)):
            if not feed_groups[fk]:
                raise ValueError(f"Missing grid feed {feeds[fk][0]}")
        self.feed_groups = feed_groups

        # Assign real Metal4 PDN nodes inside each of the 16 SRAM macro footprints
        self.sram_groups: dict[tuple[int, int], list[int]] = {}
        m4_indices = [i for i, ly in enumerate(node_lay) if ly == "Metal4"]
        m4_xy = self.xy[m4_indices]
        for bank, boxes in SRAM_BOXES.items():
            for lane, (x0, y0) in enumerate(boxes):
                mask = (
                    (m4_xy[:, 0] >= x0) & (m4_xy[:, 0] <= x0 + SRAM_W)
                    & (m4_xy[:, 1] >= y0) & (m4_xy[:, 1] <= y0 + SRAM_H)
                )
                grp = [m4_indices[k] for k in np.nonzero(mask)[0]]
                if not grp:
                    raise ValueError(f"Missing SRAM Metal4 port {bank}/{lane}")
                self.sram_groups[(bank, lane)] = grp

        registers = power_registers.terminals(layout, self.sinks, node_id)
        self.recovered = len(registers.keys() - self.sinks.keys())
        self.sinks.update(registers)
        self.ff_count = len(registers)
        self.clock_count = sum(map(len, clock_nodes.values()))
        self.clock_fraction = sum(q for group in clock_nodes.values() for _, q in group) / sum(q for _, q in iterm_nodes)
        if registers.keys() != tree["registers"].keys():
            raise ValueError("Register supply terminals differ from clock sinks")

        # Partition stdcell ITerms into nx x ny core zones
        self.zone_nodes: list[tuple[int, int, list[int]]] = []
        zone_map: dict[tuple[int, int], list[int]] = {}
        dx = (CORE_X1 - CORE_X0) / nx
        dy = (CORE_Y1 - CORE_Y0) / ny
        def zone(idx):
            x, y = self.xy[idx]
            zx = min(nx - 1, max(0, int((x - CORE_X0) / dx)))
            zy = min(ny - 1, max(0, int((y - CORE_Y0) / dy)))
            return zx, zy

        for idx in self.sinks.values():
            zone_map.setdefault(zone(idx), []).append(idx)
        # During reset PDNSim omits entire regions of quiet cells. Their
        # passive capacitance remains connected through the actual M1 taps.
        missing = {(x, y) for x in range(nx) for y in range(ny)
                   if caps["zone_logic_nf"][x][y] + caps["zone_fill_nf"][x][y] > 0} - zone_map.keys()
        self.passive_zones = sorted(missing)
        if missing:
            for name, idx in node_id.items():
                if not name.startswith("ITermNode_Metal1_"):
                    continue
                x, y = self.xy[idx]
                if CORE_X0 <= x <= CORE_X1 and CORE_Y0 <= y <= CORE_Y1 and zone(idx) in missing:
                    zone_map.setdefault(zone(idx), []).append(idx)
            if missing - zone_map.keys():
                raise ValueError("No M1 taps for a populated capacitance zone")
        for key in sorted(zone_map.keys()):
            self.zone_nodes.append((key[0], key[1], zone_map[key]))

        # Build exact port distribution matrix B (n x P) where column p sums to 1.0:
        # Feeds precede the 16 SRAM macros and the logic and clock ports.
        self.port_labels: list[str] = []
        self.port_xy: list[tuple[float, float]] = []
        b_rows: list[int] = []
        b_cols: list[int] = []
        b_vals: list[float] = []

        for fk, (fname, fx, fy) in enumerate(feeds):
            self.port_labels.append(f"feed_{fname}")
            self.port_xy.append((fx, fy))
            grp = feed_groups[fk]
            w = 1.0 / len(grp)
            for idx in grp:
                b_rows.append(idx); b_cols.append(fk); b_vals.append(w)

        for bank in range(4):
            for lane in range(4):
                x0, y0 = SRAM_BOXES[bank][lane]
                p = len(self.port_labels)
                self.port_labels.append(f"sram_b{bank}_l{lane}")
                self.port_xy.append((x0 + SRAM_W / 2.0, y0 + SRAM_H / 2.0))
                grp = self.sram_groups[(bank, lane)]
                w = 1.0 / len(grp)
                for idx in grp:
                    b_rows.append(idx); b_cols.append(p); b_vals.append(w)

        for zi, (zx, zy, items) in enumerate(self.zone_nodes):
            p = len(self.port_labels)
            self.port_labels.append(f"zone_{zx}_{zy}")
            self.port_xy.append((CORE_X0 + (zx + 0.5) * dx, CORE_Y0 + (zy + 0.5) * dy))
            # Passive capacitance is shared locally, independent of toggle rate.
            for idx in items:
                b_rows.append(idx)
                b_cols.append(p)
                b_vals.append(1.0 / len(items))

        # Give each independent clock branch its own clock and FF ports.
        # An idle domain retains decoupling but draws no clock pulses.
        groups = {"logic": logic_nodes}
        for domain, clocks in clock_nodes.items():
            # PDNSim omits zero-current sinks. A gated branch can be quiet
            # for the entire reset trace. Keep its registers and capacitance.
            if clocks or any(any(edge) for edge in tree["enable"][domain]):
                groups[f"clock:{domain}"] = clocks
            groups[f"registers:{domain}"] = [(idx, 1.) for name, idx in registers.items()
                                             if tree["registers"][name] == domain]
        for label, items in groups.items():
            if not items:
                raise ValueError(f"No supply sinks for {label}")
            port = len(self.port_labels)
            self.port_labels.append(label)
            scale = sum(q for _, q in items)
            for idx, weight in items:
                b_rows.append(idx)
                b_cols.append(port)
                b_vals.append(weight / scale)
        self.P = len(self.port_labels)
        self.B = sparse.coo_matrix((b_vals, (b_rows, b_cols)), shape=(self.n, self.P)).tocsc()

        # Ground port 0's feed nodes (Dirichlet) to factor the full resistive Laplacian once
        ref_nodes = feed_groups[0]
        diag_fix = np.zeros(self.n)
        for rn in ref_nodes:
            diag_fix[rn] = 1e6
        self.lu_ref = splu((self.G + sparse.diags(diag_fix, format="csc")).tocsc())

        # Exact multi-port impedance matrix Z_red (P-1 x P-1 relative to feed 0) -> exact Schur G_red (P x P)
        # Solve resistive response for each port p = 1..P-1
        # Store responses only at the local supply probes. Linearity lets us
        # reconstruct each 25 ps sample without factoring the mesh again.
        self.probes = [i for group in self.sram_groups.values() for i in group]
        self.macro_count = len(self.probes)
        self.probes.extend(self.sinks[name] for name in sorted(self.sinks))
        self.response = np.ones((len(self.probes), self.P))
        U_cols = np.zeros((self.P - 1, self.P - 1))
        for p in range(1, self.P):
            rhs = np.asarray(self.B[:, p].toarray()).ravel()
            u = self.lu_ref.solve(rhs)
            # Port voltages v_q = B[:, q]^T @ u for q = 1..P-1
            self.response[:, p] = u[self.probes]
            v_ports = self.B.T @ u
            U_cols[:, p - 1] = v_ports[1:]
        # Symmetrize floating-point rounding (<1e-12) and invert for exact Schur conductance
        Z_sub = 0.5 * (U_cols + U_cols.T)
        G_sub = np.linalg.inv(Z_sub)
        G_red = np.zeros((self.P, self.P))
        G_red[1:, 1:] = G_sub
        # Row/col 0 determined by exact KCL (row sums = 0)
        G_red[0, 1:] = -G_sub.sum(axis=0)
        G_red[1:, 0] = -G_sub.sum(axis=1)
        G_red[0, 0] = G_sub.sum()
        self.G_red = G_red

def gaussian_pulse(t_s: np.ndarray, t0_s: float, fwhm_s: float, charge_c: float) -> np.ndarray:
    sigma = fwhm_s / (2.0 * math.sqrt(2.0 * math.log(2.0)))
    g = np.exp(-0.5 * ((t_s - t0_s) / sigma) ** 2)
    area = g.sum() * (t_s[1] - t_s[0])
    return g * (charge_c / area) if area > 0 else np.zeros_like(t_s)


def sram_current(profile: str, t_ns: np.ndarray, skew_ns: float, operation: str):
    path = SRAM_PROFILES / f"sram-{profile}-3310mv-50ps.npz"
    meta = json.loads(path.with_suffix(".json").read_text())
    if hashlib.sha256(path.read_bytes()).hexdigest() != meta["archived_profile_sha256"]:
        raise ValueError(f"SRAM profile digest mismatch: {path}")
    with np.load(path) as data:
        phase = data["phase"]
        high = meta["high_ns"]
        time_ns = np.where(phase <= 1, phase * high, high + (phase - 1) * (40 - high))
        current = data[f"{operation}_A"]
    sampled = np.interp((t_ns - 10 - skew_ns) % 40, time_ns, current)
    # Preserve operation charge across sample rates and fractional arrival times.
    actual_pc = sampled.sum() * (t_ns[1] - t_ns[0]) * 1000
    target_pc = meta["operations"][operation]["profile_charge_pC"] * len(t_ns) * (t_ns[1] - t_ns[0]) / 40
    return sampled * (target_pc / actual_pc)


def local_response(vdd, vss):
    from scipy.spatial import cKDTree
    if vdd.sinks.keys() != vss.sinks.keys() or vdd.port_labels != vss.port_labels:
        raise ValueError("VDD and VSS ports or sink names differ")
    # Match within each macro and pair every standard cell by instance name.
    pairs = []
    offset = 0
    for key, nodes in vdd.sram_groups.items():
        grounds = vss.sram_groups[key]
        nearest = cKDTree(vss.xy[grounds]).query(vdd.xy[nodes])[1]
        pairs.extend(offset + nearest)
        offset += len(grounds)
    pairs.extend(range(offset, len(vss.probes)))
    return vdd.response, vss.response[pairs]


def land_wires(layout):
    """Use the verified CoB copper land and the placed center of each die pad."""
    feeds = die_feeds(layout)
    b = json.loads(COB_DECK.with_name("bonds.json").read_text())
    if hashlib.sha256(bond_geometry.BOARD.read_bytes()).hexdigest()!=b["cob"]:
        raise ValueError("CoB board changed")
    data=(layout/"chip_top.def").read_text()
    units=int(re.search(r"UNITS DISTANCE MICRONS (\d+)",data)[1])
    extent = re.search(r"DIEAREA \( 0 0 \) \( (\d+) (\d+) \) ;",data)
    mid=np.asarray(extent.groups(),dtype=float)/(2*units)
    wires=[]
    for pin,(_,x,y) in zip(FINGERS,feeds['VDD']+feeds['VSS'],strict=True):
        copper, prior = b['pairs'][b['pins'].index(pin)]
        landing = ([x,y]-mid)*[.001,-.001]
        if np.linalg.norm(landing-prior)>.025:
            raise ValueError(f"Check CoB to die site {pin}, placement changed")
        wires.append((np.array(copper),landing))
    return wires


def board_model():
    """DC drop from ideal J1 contacts through the CoB copper. No carrier credit."""
    raw = COB_DECK.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "ce88fa03533efbff0bc2d353d6a75c7342d87297f53bc55476913dbb449a9206":
        raise ValueError("Unrecognized CoB resistor network")
    rows = [l.split() for l in raw.decode().splitlines() if re.match(r"^Rdc[0-9]+ cob",l)]
    nodes = sorted({n for row in rows for n in row[1:3]})
    assert len(rows) == 255 and len(nodes) == 46
    g = np.zeros((len(nodes),len(nodes)))
    for _,a,b,value in rows:
        i,j = nodes.index(a),nodes.index(b)
        k = 1/float(value)
        g[i,i] += k
        g[j,j] += k
        g[i,j] -= k
        g[j,i] -= k
    for pin in (9,62,46,54,19,10,18,25,45,53,61,11,44,24):
        i = nodes.index(f"cobU101_{pin}")
        g[i,i] += 1/0.090
    sel = [nodes.index(f"cobU102_{pin}") for pin in FINGERS]
    z = np.linalg.inv(g)[np.ix_(sel,sel)]
    assert np.linalg.eigvalsh(z).min() > 0 and np.max(np.abs(z[:N,N:])) < 1e-10
    board = dict(axes=list(AXES), temperature_C=85, positive_ohm=z[:N,:N],ground_ohm=z[N:,N:])
    return dict(meshes={"tight":board}, board_sha256={"cob":hashlib.sha256(bond_geometry.BOARD.read_bytes()).hexdigest()},
                matrix_sha256=hashlib.sha256(z.astype('<f8').tobytes()).hexdigest())

def recorded_currents(commands, timing, profile, bound, time_ns):
    """Replay each cycle at each bank's own clock, including simultaneous reads."""
    if len(commands) != 5 or len(timing["banks"]) != 4:
        raise ValueError("Expected five cycles and four SRAM banks")
    cycles = []
    for bank, op in commands:
        if bank is None and op == "idle":
            cycles.append({})
        elif bank in range(4) and op in ("write", "read"):
            cycles.append({bank: op})
        elif op == "read" and bank in ([0, 2], [1, 2]):
            cycles.append(dict.fromkeys(bank, op))
        else:
            raise ValueError("Unexpected SRAM command")
    result = np.empty((5 * len(time_ns), 16))
    for bank, bounds in enumerate(timing["banks"]):
        sequence = [cycle.get(bank, "idle") for cycle in cycles]
        waves = {op: sram_current(profile, time_ns, bounds[bound], op) for op in set(sequence)}
        result[:, 4*bank:4*bank+4] = np.concatenate([waves[op] for op in sequence])[:, None]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--layout", type=Path, help="Directory with chip_top.{odb,sdc} (default: selected candidate or <build>/eco-final)")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--refine-zones", action="store_true", help="Double the logic port resolution on both axes")
    parser.add_argument("--workload", choices=power_activity.WORKLOADS, default="q8")
    parser.add_argument("--as-placed-only", action="store_true",
                        help="Run both operating windows and all SRAM cases, skip artificial sensitivities")
    parser.add_argument("--core-current-scale", type=float, default=1.0,
                        help="Sensitivity multiplier on logic, clocks and registers only (at least 1)")
    parser.add_argument("--recorded-window-only", action="store_true",
                        help="Only the five captured SRAM commands with placed capacitance, no bank cross-product")
    parser.add_argument("--bond-profile", choices=bond_geometry.PROFILE, default="high")
    parser.add_argument("--bond-resistance-ohm", type=float,
                        help="Override the geometry-based hot copper estimate for all wires (sensitivity only)")
    parser.add_argument("--extra-source-loss-mv", type=float, default=0,
                        help="Additional sustained loss beyond the breaker and full ripple allowances")
    parser.add_argument("--coincident-clocks", action="store_true", help="Group all clock buffers at each nominal edge")
    parser.add_argument("--first-cycle", type=int, help="Replay this five-cycle offset instead of the busiest window")
    parser.add_argument("--force-clocks-on", action="store_true", help="Matched control with all phase enables forced high in simulation")
    parser.add_argument("--quiet-reset-metadata", action="store_true",
                        help="Diagnostic only. Suppress six metadata pulses during warm reset in simulation")
    parser.add_argument("--step-ps", type=int, choices=(5, 10, 25, 50), default=25)
    args = parser.parse_args()
    if not math.isfinite(args.core_current_scale) or args.core_current_scale < 1:
        parser.error("--core-current-scale must be finite and at least 1")

    if args.bond_resistance_ohm is not None and (not math.isfinite(args.bond_resistance_ohm)
                                                 or args.bond_resistance_ohm <= 0):
        parser.error("--bond-resistance-ohm must be finite and positive")
    if not math.isfinite(args.extra_source_loss_mv) or args.extra_source_loss_mv < 0:
        parser.error("--extra-source-loss-mv must be finite and nonnegative")
    board_data = board_model()
    build = args.build.resolve()
    layout = (args.layout or routed_layout(build)).resolve()
    work = args.out.resolve() if args.out else layout / "transient-ir"
    work.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((build / "resolved-config.json").read_text())

    t0 = time.perf_counter()
    print("[1/4] Capturing routed gate activity and extracting power grids...", flush=True)
    vcd = power_activity.capture(build, layout, work, args.first_cycle, args.force_clocks_on,
                                 args.workload, args.quiet_reset_metadata, dual_reads=True)
    capture = json.loads((work / "activity.json").read_text())
    activity = {name: power_activity.measure_clocks(work / f"{name}.vcd") for name in ("busy", "high-activity")}
    tree = activity["busy"]
    if args.quiet_reset_metadata:
        meta = capture["reset_metadata_pin"].split("/")[0]
        if any(value != 0.25 for edge in tree["enable"][meta] for value in edge):
            raise ValueError("Expected exactly two metadata pulses during the eight-cycle control")
    if args.force_clocks_on and (tree["gates"] != set(capture["forced_gate_pins"])
                                or any(value != 1 for masks in tree["enable"].values()
                                       for edge in masks for value in edge)):
        raise ValueError("Force control did not produce a full-rate clock on every branch")
    nx, ny = (16, 12) if args.refine_zones else (8, 6)
    caps = power_caps.estimate(layout / "chip_top.def", nx, ny)
    timing = power_timing.measure(layout, work, cfg)
    vdd_sp, vss_sp, power = export_power_grid(
        layout / "chip_top.odb", layout / "chip_top.sdc",
        layout / "signoff/spef/nom.spef", cfg, work, vcd,
    )
    print(f"      Power groups (mW) {power}", flush=True)
    edges = power_edges.estimate(work, layout, cfg, activity, warm_reset=args.workload == "warm-reset")
    print("      Replayed clock power (mW)", edges["clocks"]["busy_mw"], edges["clocks"]["high-activity_mw"], flush=True)
    registers, register_current = power_registers.estimate(
        work, layout, args.step_ps, activity, Path(cfg["PDK_ROOT"]) / "gf180mcuD")
    print("      Added register internal power (mW)", registers["busy"]["internal_mw"],
          registers["high-activity"]["internal_mw"], flush=True)
    print(f"[2/4] Loading tight board impedance and {args.bond_profile} bond profile...", flush=True)
    board = board_data["meshes"]["tight"]
    R_board_vdd = np.asarray(board["positive_ohm"], dtype=float)
    R_board_vss = np.asarray(board["ground_ohm"], dtype=float)
    L_bond_nh, bonds = bond_geometry.profile(args.bond_profile, FINGERS, wires=land_wires(layout))
    if bonds["labels"] != [rail + "-" + name for rail in ("VDD", "VSS") for name in board["axes"]]:
        raise ValueError("Mismatched board and bond order")
    wire_r = bond_geometry.copper_resistance(bonds, board["temperature_C"])
    if args.bond_resistance_ohm is not None:
        wire_r = np.full(2*N, args.bond_resistance_ohm)
    bonds.update(resistance_ohm=wire_r.tolist(), profile=args.bond_profile,
                 resistance_model="fixed sensitivity" if args.bond_resistance_ohm is not None
                 else "assumed 85 C copper, no attachment resistance")
    R_bond = np.diag(wire_r)
    R_ext = np.zeros((2*N, 2*N))
    R_ext[:N, :N] = R_board_vdd + R_bond[:N, :N]
    R_ext[N:, N:] = R_board_vss + R_bond[N:, N:]

    R_METAL_SCALE = 1.28
    t1 = time.perf_counter()
    print(f"[3/4] Factoring routed VDD & VSS SPICE meshes (metal R scale={R_METAL_SCALE}x)...", flush=True)
    sites = die_feeds(layout)
    mesh_v = ExactPdnMesh(vdd_sp, sites["VDD"], R_METAL_SCALE, nx, ny, layout, tree, caps)
    mesh_g = ExactPdnMesh(vss_sp, sites["VSS"], R_METAL_SCALE, nx, ny, layout, tree, caps)
    for grid in (mesh_v, mesh_g):
        if grid.ff_count != sum(registers["cells"].values()) or grid.clock_count != edges["clocks"]["cells"]:
            raise ValueError("Clock or FF ports do not cover the reported switching population")
    if not np.isclose(mesh_v.clock_fraction, mesh_g.clock_fraction):
        raise ValueError("Rail clock load fractions differ")
    hv, hg = local_response(mesh_v, mesh_g)
    P = mesh_v.P
    print(f"      VDD={mesh_v.n:,} nodes, VSS={mesh_g.n:,} nodes -> {P}-port resistive reduction in {time.perf_counter()-t1:.2f}s", flush=True)

    # 100 mA DC check & five-feed pad-neck EM
    # Isolated core model at the low socket limit. Coupled board analysis is separate.
    U11_LOW_V = 3.425 * (1-0.0015)
    BREAKER_V = 0.0
    RIPPLE_V = 0.0
    V_SRC = U11_LOW_V - BREAKER_V - RIPPLE_V - args.extra_source_loss_mv * 1e-3
    Rv_inv = np.linalg.inv(R_ext[:N, :N])
    Rg_inv = np.linalg.inv(R_ext[N:, N:])

    G_dc_v = mesh_v.G_red.copy(); G_dc_v[:N, :N] += Rv_inv
    G_dc_g = mesh_g.G_red.copy(); G_dc_g[:N, :N] += Rg_inv
    w_logic_p = np.zeros(P)
    logic_index = mesh_v.port_labels.index("logic")
    w_logic_p[logic_index] = edges["busy_mw"]
    for d, e, _, mw in edges["clocks"]["busy_bins_mw"]:
        w_logic_p[mesh_v.port_labels.index(f"clock:{d}")] += mw * sum(tree["enable"][d][e]) / 5
    for domain, mw in registers["busy"]["domain_mw"].items():
        w_logic_p[mesh_v.port_labels.index(f"registers:{domain}")] = mw
    for mesh in (mesh_v, mesh_g):
        if not np.allclose(mesh.B.sum(axis=0), 1) or mesh.B.data.min() < 0:
            raise ValueError("Invalid spatial weights")
    w_logic_p /= w_logic_p.sum()

    dv_100 = np.linalg.solve(G_dc_v, 0.100 * w_logic_p)
    dg_100 = np.linalg.solve(G_dc_g, 0.100 * w_logic_p)
    i_pad_vdd = Rv_inv @ dv_100[:N]
    i_pad_vss = Rg_inv @ dg_100[:N]

    NECK_UM = 6 * 9.5
    EM_85C_MA = NECK_UM * 2.09   # 119.1 mA
    EM_125C_MA = NECK_UM * 0.67  # 38.2 mA
    print("\n=== 5-FEED DC & PAD-NECK EM CHECK (100 mA steady load, 85 C hot metal + board + bonds) ===")
    print(f"  VDD pad split ({AXES}): {(i_pad_vdd*1e3).round(2).tolist()} mA (max {max(i_pad_vdd)*1e3/EM_85C_MA*100:.1f}% of 85C limit)")
    print(f"  VSS pad split ({AXES}): {(i_pad_vss*1e3).round(2).tolist()} mA (max {max(i_pad_vss)*1e3/EM_85C_MA*100:.1f}% of 85C limit)")

    dt = args.step_ps * 1e-12
    n_steps = 200000 // args.step_ps
    t_s = np.arange(n_steps) * dt
    # Use TT extracted charge at each clock cell. Clock domains keep their
    # actual rise/fall masks in the selected five cycles and their measured
    # average rates over the burst. The two cases can differ substantially.
    pulses = {name: np.zeros((n_steps, P - logic_index)) for name in activity}
    for window, trace in activity.items():
        for domain, edge, delay, mw in edges["clocks"][window + "_bins_mw"]:
            if args.coincident_clocks:
                delay = 23 * edge
            pulse = gaussian_pulse(t_s[:n_steps // 5], (10 + delay) * 1e-9, 0.60e-9, mw * 1e-3 * 40e-9 / 3.3)
            col = mesh_v.port_labels.index(f"clock:{domain}") - logic_index
            pulses[window][:, col] += np.outer(trace["enable"][domain][edge], pulse).ravel()
        for domain, wave in register_current[window].items():
            col = mesh_v.port_labels.index(f"registers:{domain}") - logic_index
            pulses[window][:, col] = wave
        expected = edges["clocks"][window + "_mw"] + registers[window]["internal_mw"]
        if not np.isclose(pulses[window].sum(axis=1).mean() * 3300, expected):
            raise ValueError("Missing clock or register charge")
    windows = {}
    for key in ("busy", "high-activity", "concentrated"):
        mw = edges["busy_mw"] if key == "busy" else edges["peak_mw"]
        q_logic = mw * 1e-3 * 40e-9 / 3.3
        # Keep the prior narrow, nearly coincident edge as a sensitivity.
        bins = edges[key] if key != "concentrated" else [(0.15, 275/315), (23.10, 40/315)]
        if not np.isclose(sum(weight for _, weight in bins), 1):
            raise ValueError(f"Incomplete energy histogram for {key}")
        one_cycle = np.zeros(n_steps // 5)
        for offset, weight in bins:
            phase = (t_s[:len(one_cycle)] - (10 + offset) * 1e-9 + 20e-9) % 40e-9 - 20e-9
            width = 0.70e-9 if offset >= 23 else 0.80e-9
            pulse = np.exp(-4 * np.log(2) * (phase / width) ** 2)
            one_cycle += pulse * (weight * q_logic / (pulse.sum() * dt))
        windows[key] = np.tile(one_cycle, 5)

    L_dt = L_bond_nh * 1e-9 / dt
    if np.linalg.eigvalsh(L_dt).min() <= 0:
        raise ValueError("Bond inductance matrix is not positive definite")
    print(f"[4/4] Local voltage replay at {args.step_ps} ps over 200 ns", flush=True)
    results = []
    placed_only = args.as_placed_only or args.recorded_window_only
    for fill in ((True,) if placed_only else (True, False)):
        C_port = np.zeros(P)
        C_port[MACROS] = caps["sram_nf"] * 1e-9 / 16
        for i, (x, y, _) in enumerate(mesh_v.zone_nodes, N + 16):
            total = caps["zone_logic_nf"][x][y]
            if fill:
                total += caps["zone_fill_nf"][x][y]
            C_port[i] = total * 1e-9
        expected_nf = caps["logic_nf"] + caps["sram_nf"] + (caps["fill_nf"] if fill else 0)
        if not np.isclose(C_port.sum() * 1e9, expected_nf, rtol=1e-9):
            raise ValueError("Rail replay dropped placed capacitance")
        c_dt = C_port / dt
        # Exact P-port MNA: unknowns [dv_v(P), dv_g(P), i_pad(2*N)]
        A = np.zeros((2 * P + 2*N, 2 * P + 2*N))
        A[:P, :P] = mesh_v.G_red + np.diag(c_dt)
        A[:P, P:2*P] = np.diag(c_dt)
        A[P:2*P, :P] = np.diag(c_dt)
        A[P:2*P, P:2*P] = mesh_g.G_red + np.diag(c_dt)
        for fk in range(N):
            A[fk, 2*P + fk] = 1.0
            A[2*P + fk, fk] = -1.0
            A[P + fk, 2*P + N + fk] = 1.0
            A[2*P + N + fk, P + fk] = -1.0
        A[2*P:, 2*P:] = R_ext + L_dt
        A_inv = np.linalg.inv(A)

        if args.recorded_window_only:
            current = np.zeros((n_steps, P))
            current[:, logic_index:] = pulses["high-activity"]
            current[:, logic_index] = windows["high-activity"]
            current[:, logic_index:] *= args.core_current_scale
            for profile in ("bank1b3", "bank3b1-highc"):
                for bound in ("min_ns", "max_ns"):
                    current[:, MACROS] = recorded_currents(
                        capture["sram_commands"], timing, profile, bound, t_s[:n_steps // 5] * 1e9)
                    stage = work / ("em-" + str(len(results)))
                    rec = solve(current, A_inv, L_dt, c_dt, hv, hg, mesh_v, dt, V_SRC, stage)
                    rec.update(profile=profile, skew_bound=bound, window="high-activity",
                               fill=True, c_total_nf=float(C_port.sum() * 1e9))
                    results.append(rec)
                    print(f"Recorded {profile} {bound}: {rec['min_vdd_minus_vss_V']:.6f} V", flush=True)
            continue

        for window, waveform in windows.items():
            if args.as_placed_only and window == "concentrated":
                continue
            for bank, bounds in enumerate(timing["banks"]):
                for profile in ("bank1b3", "bank3b1-highc"):
                    for skew in (bounds["min_ns"], bounds["max_ns"]):
                        for operation in (("idle",) if args.workload == "warm-reset" else ("write", "read")):
                            active = sram_current(profile, t_s * 1e9, skew, operation)
                            idle = sram_current(profile, t_s * 1e9, skew, "idle")
                            current = np.zeros((n_steps, P))
                            current[:, logic_index:] = pulses["busy" if window == "busy" else "high-activity"]
                            current[:, logic_index] = waveform
                            current[:, logic_index:] *= args.core_current_scale
                            current[:, MACROS] = idle[:, None]
                            current[:, N+bank*4:N+4+bank*4] = active[:, None]
                            rec = solve(current, A_inv, L_dt, c_dt, hv, hg, mesh_v, dt, V_SRC)
                            rec.update(active_bank=None if operation == "idle" else bank,
                                       profile=profile, operation=operation, skew_ns=skew,
                                       window=window, fill=fill, c_total_nf=float(C_port.sum() * 1e9))
                            results.append(rec)
            worst = min(r["min_vdd_minus_vss_V"] for r in results if r["fill"] == fill and r["window"] == window)
            print(f"{window} fill={fill}: {worst:.5f} V", flush=True)

    summary = {
        "scope": __doc__,
        "assumptions": "Five cycles. Logic activity averaged per window. Clock and register pulses use "
                       "measured burst rates or the short window's actual edge masks. Each domain has its "
                       "own routed spatial sinks. Disabled data-pin currents, glitches and pad power excluded. "
                       "Logic pulse widths 0.7/0.8 ns, clock 0.6 ns. Unloaded TT SPICE register currents "
                       "are added separately. Concentrated and no-fill cases are sensitivities.",
        "step_ps": args.step_ps,
        "workload": capture["workload"],
        "core_current_scale": args.core_current_scale,
        "clock_arrivals": "coincident per edge" if args.coincident_clocks else "TT routed Y midpoints",
        "netlist_sha256": hashlib.sha256((layout / "chip_top.pnl.v").read_bytes()).hexdigest(),
        "vcd_sha256": hashlib.sha256(vcd.read_bytes()).hexdigest(),
        "vcd_power_mW": power,
        "window_selection": capture["high_activity"],
        "sram_commands": capture["sram_commands"],
        "forced_gate_pins": capture["forced_gate_pins"],
        "reset_metadata_pin": capture["reset_metadata_pin"],
        "modeled_core_mW": {window: args.core_current_scale * (edges["busy_mw" if window == "busy" else "peak_mw"]
                                  + edges["clocks"][window + "_mw"] + registers[window]["internal_mw"])
                            for window in activity},
        "registers": registers,
        "timing": timing,
        "logic_edges": edges,
        "capacitance": caps,
        "passive_zones": {"VDD": mesh_v.passive_zones, "VSS": mesh_g.passive_zones},
        "probes": {"macro": mesh_v.macro_count, "logic": len(mesh_v.sinks),
                   "registers": mesh_v.ff_count, "recovered": mesh_v.recovered,
                   "clock": mesh_v.clock_count, "clock_fraction_before_registers": mesh_v.clock_fraction},
        "vdd_nodes": mesh_v.n,
        "vss_nodes": mesh_g.n,
        "port_labels": mesh_v.port_labels,
        "feed_locations_um": sites,
        "feed_nodes_um": {rail: [m.xy[group].tolist() for group in m.feed_groups]
                          for rail, m in (("VDD", mesh_v), ("VSS", mesh_g))},
        "ports": P,
        "grid": [nx, ny],
        "bond_wires": bonds,
        "board_sha256": board_data["board_sha256"],
        "board_matrix_sha256": board_data["matrix_sha256"],
        "source_budget_V": {"socket_low": U11_LOW_V,
                            "full_capacitive_ripple": RIPPLE_V, "additional_loss": args.extra_source_loss_mv * 1e-3},
        "sram_mode": "recorded five-cycle commands" if args.recorded_window_only else "bank cross-product",
        "v_src_low_minus_ripple_V": V_SRC,
        "metal_r_scale": R_METAL_SCALE,
        "dc_100mA_vdd_pad_mA": (i_pad_vdd * 1e3).tolist(),
        "dc_100mA_vss_pad_mA": (i_pad_vss * 1e3).tolist(),
        "em_85C_limit_per_pad_mA": EM_85C_MA,
        "em_125C_limit_per_pad_mA": EM_125C_MA,
        "transient_cases": results,
        "as_placed_pass_3V": all(r["min_vdd_minus_vss_V"] >= 3 for r in results if r["fill"] and r["window"] != "concentrated"),
        "concentrated_pass_3V": None if placed_only else all(
            r["min_vdd_minus_vss_V"] >= 3 for r in results if r["window"] == "concentrated"),
        "no_fill_pass_3V": None if placed_only else all(r["min_vdd_minus_vss_V"] >= 3 for r in results
                               if not r["fill"] and r["window"] != "concentrated"),
    }
    report = work / "transient-ir-report.json"
    report.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Saved {report} in {time.perf_counter()-t0:.1f} s")
    if max(i_pad_vdd.max(), i_pad_vss.max()) * 1e3 > EM_85C_MA:
        raise SystemExit("100 mA steady pad split exceeds the 85 C limit")
    if not summary["as_placed_pass_3V"]:
        raise SystemExit("Isolated die power screen fell below 3.0 V")


def solve(current, inverse, L_dt, c_dt, hv, hg, mesh, dt, source, save=None):
    """Integrate port voltages, reconstruct paired terminal drops in time blocks."""
    count, ports = current.shape
    drop = np.zeros(ports)
    pads = np.zeros(2*N)
    injections = np.empty_like(current)
    feeds = np.empty((count, 2*N))
    pad_wave = np.empty_like(feeds)
    for k, load in enumerate(current):
        rhs = load + c_dt * drop
        sol = inverse @ np.concatenate((rhs, rhs, L_dt @ pads))
        new_drop = sol[:ports] + sol[ports:2*ports]
        pads = sol[2*ports:]
        pad_wave[k] = pads
        injections[k] = load - c_dt * (new_drop - drop)
        feeds[k, 0] = sol[0]
        feeds[k, N] = sol[ports]
        # Reference column zero carries the reference feed voltage. Other
        # feed columns carry current injections relative to that reference.
        feeds[k, 1:N] = -pads[1:N]
        feeds[k, N+1:] = -pads[N+1:]
        drop = new_drop

    assert np.max(np.abs(pad_wave[:,:N].sum(axis=1) - injections[:, N:].sum(axis=1))) < 1e-7
    assert np.max(np.abs(pad_wave[:,N:].sum(axis=1) - injections[:, N:].sum(axis=1))) < 1e-7
    if save is not None:
        save.mkdir(exist_ok=True)
        np.savez_compressed(save / "injections.npz",internal_A=-injections[:,N:],
                            positive_A=pad_wave[:,:N],negative_A=-pad_wave[:,N:])
    split = mesh.macro_count
    response = np.vstack((hv[:, :N].T, hg[:, :N].T, (hv[:, N:] + hg[:, N:]).T))
    levels = np.column_stack((feeds, injections[:, N:]))
    maxima = np.zeros((count, 2))
    for start in range(0, count, 128):
        sl = slice(start, start + 128)
        local = levels[sl] @ response
        maxima[sl, 0] = local[:, :split].max(axis=1)
        maxima[sl, 1] = local[:, split:].max(axis=1)
    k, kind = np.unravel_index(maxima.argmax(), maxima.shape)
    idx = (levels[k] @ response).argmax()
    return {
        "pad_mean_abs_mA":(np.abs(pad_wave).mean(axis=0)*1000).tolist(),
        "min_vdd_minus_vss_V": source - maxima.max(),
        "min_sram_V": source - maxima[:, 0].max(),
        "min_stdcell_m1_V": source - maxima[:, 1].max(),
        "worst_t_ns": k * dt * 1e9,
        "worst_kind": ("SRAM_M4", "STDCELL_M1")[kind],
        "worst_xy_um": mesh.xy[mesh.probes[idx]].tolist(),
    }


if __name__ == "__main__":
    main()
