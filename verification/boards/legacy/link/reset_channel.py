"""Simulate Rev 3 reset on the extracted J21 → U8 → R67 → J1 → GF180 channel.

Use KiCad Python for extract. Then run models with macOS KiCad installed, and
solver, pex and simulate in the pinned development shell. Use simulate
--series 41.2 for an alternate R67 then repeat with --cross-passives for
the independent passive check. Use report to re-read existing waveforms.
The TI archive is https://www.ti.com/lit/zip/scem198, kept outside Git.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

from measure import HERE, ROOT, checked_hashes, command, save, sha

BUILD = ROOT / "build/asic/profile2-warm-reset"
PREVIOUS = ROOT / "build/verification/phase2"
OUT = ROOT / "build/verification/phase3/reset-channel"
MB = ROOT / "build/boards/fixtures/motherboard/kr260-motherboard.kicad_pcb"
COB = ROOT / "artifacts/boards/mezzanine-1x0p5.kicad_pcb"
PINS = ROOT / "hardware/targets/kr260-host/pins"
TI = "e9c1d6466af5e7c04419b38beca01b344c686de047349ba7b9d190fc1d404d09"
HISTORIC = "fc48472cbaef7ff2fcffe7cdf25c51832f31e554"
HELPERS = {
    "ibis": "7d8312633b1b60a16caf81495bcbba9d62a437aa2d4d9cec9b142836ca628bb0",
    "channel": "20c64d65bc780be131661094739d55a2835e0d9ad61a445b8e0f9f1df6b3eccb",
}


def read(path):
    return json.loads(path.read_text())


def mesh_digest(graph):
    """Identify the reviewed reset route independently of the fitted R67 value."""
    raw = graph["raw"]
    pads = [dict(pad) for pad in raw["pads"]]
    (series,) = [pad for pad in pads if pad["name"] == "R67.2"]
    del series["value"]
    canonical = json.dumps(dict(raw, pads=pads), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def check_reset_route(graph):
    """Require the reviewed five-via tree and its single RN20 pull-down tap."""
    if graph["cycle_rank"] or mesh_digest(graph) != "fc9aa960075960c43f1cbd144def2f0b2865054473f53afcb3a1943e9044fe02":
        raise ValueError("Review changed MOD_reset_n geometry before simulation")


def extract(work):
    import wx

    wx.Log.EnableLogging(False)
    app = wx.AppConsole()
    import pcbnew as pcb
    from extract import checked_graphs, inventory

    manifest = read(ROOT / "hardware/boards/shared/references/cob/manifest.json")
    checked_hashes({str(COB): manifest["board_source"]["sha256"]})
    mb = pcb.LoadBoard(str(MB))
    _, pads, fp = inventory(mb)
    if [fp[x]["value"] for x in ("U8", "RN18", "RN20")] != ["SN74LVC541A", "10k", "10k"]:
        raise ValueError("Review changed reset components")
    roles = {
        "HOST_reset_n": {"source": "J21.7", "receiver": "U8.7", "pull_down": "RN18.2"},
        "Net-(U8-Y6)": {"source": "U8.13", "receiver": "R67.1"},
        "MOD_reset_n": {"source": "R67.2", "receiver": "J1.7", "pull_down": "RN20.1"},
    }
    for net, mapping in roles.items():
        if any(pads[v]["net"] != net for v in mapping.values()):
            raise ValueError(net)
    _, graphs = checked_graphs(MB, roles)
    check_reset_route(graphs["MOD_reset_n"])
    _, cob = checked_graphs(COB, {"/rst_n": {"source": "U101.7", "receiver": "U102.2"}})
    graphs.update(cob)
    for key, g in graphs.items():
        print(key, g["drawn_trace_mm"], len(g["raw"]["vias"]), g["terminals"], g["copper_thickness_mm"])
        if len(g["raw"]["pads"]) != len(g["terminals"]):
            raise ValueError("Extra reset terminal")
    (pin,) = [
        p
        for p in read(PINS / "kr260-pins.json")["pins"]
        if p["header"] == "J21" and p["schematic_contact"] == 7
    ]
    if pin["fpga_package_ball"] != "AG14" or pin["on_carrier_pullup_ohm"]:
        raise ValueError("Unexpected host pin")
    hashes = {
        str(p): sha(p) for p in [MB, COB, PINS / "kr260-pins.json", HERE / "geometry.py", HERE / "extract.py"]
    }
    save(work / "native.json", {"inputs": hashes, "graphs": graphs, "host": pin, "R67": fp["R67"]["value"]})
    del app


def reviewed_source(name):
    """Allow a shallow checkout to use the same hash-checked helper snapshot."""
    snapshot = ROOT / "artifacts/releases/rev3-dec7/inputs/reset" / name
    if snapshot.is_file():
        return snapshot.read_bytes()
    return subprocess.check_output(
        ["git", "show", f"{HISTORIC}:hardware/sim/link/{name}"], cwd=ROOT
    )


def helpers(work):
    # Materialize only the two reviewed historical primitives. Verify their
    # exact bytes before import. No checkout or writes to production sources.
    (work / "config.json").write_bytes((HERE / "config.json").read_bytes())
    for name, digest in HELPERS.items():
        path = work / (name + ".py")
        if not path.exists():
            path.write_bytes(reviewed_source(name + ".py"))
        checked_hashes({str(path): digest})
        spec = importlib.util.spec_from_file_location(name, path)
        module = sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules["ibis"], sys.modules["channel"]


def models(work, host, archive):
    ibis, channel = helpers(work)
    os.environ["KICAD_CACHE_HOME"] = str(work / "cache")
    ti = work / "sn74lvc541a.ibs"
    if not ti.exists():
        with ZipFile(archive) as z:
            ti.write_bytes(z.read(ti.name))
    checked_hashes({str(ti): TI})
    if not re.search(r"(?m)^AG14\s+reset_n\s+HD_LVCMOS33_S_4\s*$", host.read_text()):
        raise ValueError("Unexpected FPGA reset drive or location")
    result = {}
    for which, source, component, pin, model, kind in [
        ("host", host, "zynquplus", "AG14", "HD_LVCMOS33_S_4", "output"),
        ("in", ti, "LVC541A_PW", "7", "LVC541A_IN_33", "input"),
        ("out", ti, "LVC541A_PW", "13", "LVC541A_OUT_33", "output"),
    ]:
        for corner in ("min", "typ", "max"):
            dest = work / "models" / (which + "-" + corner + "-" + sha(source)[:12])
            if (dest / "model.json").exists():
                obj = read(dest / "model.json")
                checked_hashes(
                    {str(source): obj["original_ibis_sha256"], str(dest / "model.spice"): obj["model_sha256"]}
                )
            else:
                if dest.exists():
                    import uuid

                    dest.rename(dest.with_name(dest.name + "-partial-" + uuid.uuid4().hex[:8]))
                obj = ibis.export_ibis(
                    source,
                    component,
                    pin,
                    model,
                    corner,
                    kind,
                    dest,
                    on_ns=40,
                    off_ns=40,
                    delay_ns=20,
                    cycles=2,
                    package_strategy="matrix_diagonal" if which == "host" else None,
                )
            result[which, corner] = obj
    return channel, result


PROFILE = {"ff": "fast", "tt": "nominal", "ss": "weak"}
PDK = ROOT / "artifacts/pdk-18519922/gf180mcuD"
CELL = "gf180mcu_ocd_io__in_c"


def query(work, build):
    import rev3_sta as sta
    from implement import routed_layout

    layout = routed_layout(build)
    cfg = read(build / "resolved-config.json")

    def cap(name):
        script = sta.setup(layout, cfg, name, {s: 5.0 for s, _, _ in sta.RETURNS}, []).split(
            "report_check_types"
        )[0]
        script += """set sta_report_default_digits 9
report_net [get_full_name [get_nets -of_objects [get_pins rst_n_pad/Y]]]
"""
        raw = sta.run_openroad(work / "loads" / name, "query", script, 1)
        if "rst_n_pad/Y output (gf180mcu_ocd_io__in_c)" not in raw:
            raise ValueError("Unexpected reset pad")
        match = re.search(r"Total capacitance:\s+([\d.]+)(?:\s*-\s*([\d.]+))?", raw)
        return name, float(match[2] or match[1])

    with ThreadPoolExecutor(3) as pool:
        return dict(pool.map(cap, sta.CORNERS))


def downstream(channel, native, profile, series):
    g = native["graphs"]
    cfg = channel.PROFILES[profile]
    p = channel.PARASITICS[cfg["passive"]]
    # U8.13, J1.7, RN20.1 and both CoB ends. R67 has separate pads.
    landing = p["landing_c_pf"] / 5

    def wire(net, pre, a, b, z):
        # Run the reviewed branch model on every reduced edge. Mesh
        # segments are short and explicitly lumped including their copper.
        graph = g[net]
        if graph["cycle_rank"] == 0:
            return channel.copper(graph, {**p, "motherboard_z": z}, pre, a, b, landing, cfg["temperature_c"])
        nodes = {n["id"]: pre + "_" + n["id"] for n in graph["nodes"]}
        pins = graph["terminals"]
        nodes[pins["source"]["node"]] = a
        nodes[pins["receiver"]["node"]] = b
        lines = []
        for e in graph["reduced_edges"]:
            ident = pre + e["id"]
            x, y = nodes[e["a"]], nodes[e["b"]]
            if e["kind"] == "via":
                lines += [
                    f"R{ident} {x} {ident} {p['via_r_ohm']}",
                    f"L{ident} {ident} {y} {p['via_l_nh']}n",
                    f"C{ident}a {x} 0 {p['via_c_pf'] / 2}p",
                    f"C{ident}b {y} 0 {p['via_c_pf'] / 2}p",
                ]
            else:
                lines += channel.transmission(
                    ident,
                    x,
                    y,
                    e["length_mm"],
                    e["width_mm"],
                    graph["copper_thickness_mm"][str(e["layer"])],
                    z,
                    p["ps_mm"],
                    cfg["temperature_c"],
                    lumped=bool(e.get("local_cycle_ids")) or e["length_mm"] < 1,
                )
        for patch in graph["contact_patches"]:
            if patch["collapsed_drawn_trace_mm"]:
                lines.append(
                    f"C{pre}_{patch['id']} {nodes[patch['node']]} 0 {channel.contact_cap_pf(graph, patch, p)}p"
                )
        pull = nodes[pins["pull_down"]["node"]]
        return lines + [f"Rpull {pull} 0 10000", f"Cpull {pull} 0 {landing}p", f"Cj1 {b} 0 {landing}p"]

    return [
        *wire("Net-(U8-Y6)", "pre", "src", "r_in", p["motherboard_z"]),
        *channel.series(p, series),
        *wire("MOD_reset_n", "post", "r_out", "motherboard_contact", p["motherboard_z"]),
        *channel.connector(p),
        *wire("/rst_n", "cob", "module_contact", "land", p["cob_z"]),
        f"Rbond land bond {p['bond_r_ohm']}",
        f"Lbond bond rx {p['bond_l_nh']}n",
        f"Cbond rx 0 {p['bond_c_pf']}p",
    ]


def refined_pair(at_step):
    """Retain timestep failures and use two independent completed refinements."""
    good = []
    for step in (10, 9, 8, 6, 5, 4, 3):
        if good and step > 5:
            continue
        row = at_step(step)
        if row is not None:
            good.append(row)
            if len(good) == 2:
                return good
    raise ValueError("Two converged reset transients are required")


def sim_dir(work, name, profile, leg, series, step, shunt):
    suffix = f"-C{shunt}pF" if shunt and leg == "pad" else ""
    return work / f"spice-{name}-{profile}-{leg}-R{series}-{step}p{suffix}"


def run_case(work, channel, native, model, loads, case, shunt=0):
    import numpy as np
    from rev3_spice import PVT

    name, profile, leg, series, step = case
    host = leg == "host"
    driver_corner = name.split("-")[-1] if host else channel.PROFILES[PROFILE[name.split("_")[1]]]["corner"]
    key = ("host" if host else "out", driver_corner)
    src = model[key]
    d = sim_dir(work, name, profile, leg, series, step, shunt)
    d.mkdir(exist_ok=True)
    deck = [
        "Reset edge with matched reference driver",
        f'.include "{src["model_path"]}"',
        f"Xdrv 0 src {src['subcircuit']}",
        f"Xref 0 ref {src['subcircuit']}",
    ]
    if host:
        view = {
            "motherboard_graphs": native["graphs"],
            "hosts": {
                "reset_n": {
                    "host": native["host"],
                    "net": "HOST_reset_n",
                    "receiver": {"value": "SN74LVC541A"},
                    "series_resistor": None,
                }
            },
        }
        lines, _ = channel.host_channel(view, "reset_n", profile, model["in", driver_corner])
        deck += ["Rref ref 0 1meg", *lines]
        nodes = ["ref", "rx", "xreceiver.die0"]
        thresholds = [(1.65,), (0.8, 1.5, 2.0), (0.8, 1.5, 2.0)]
    else:
        temp, v, device = PVT[name.split("_")[1]]
        for path in (PDK / "libs.tech/ngspice").iterdir():
            if not (d / path.name).exists():
                (d / path.name).symlink_to(path.resolve())
        # Zero-volt probes in the matched clamp-diode branches. The
        # rail probes also see displacement and internal switching current.
        pex_text = (work / "pex/norm-pex.spice").read_text()
        neg, n = re.subn(r"(?m)^(D\d+) DVSS (\S+) diode_nd2ps_06v0 ", r"\1 vlow \2 diode_nd2ps_06v0 ", pex_text)
        pos, k = re.subn(r"(?m)^(D\d+) (\S+) DVDD diode_pd2nw_06v0 ", r"\1 \2 vhigh diode_pd2nw_06v0 ", neg)
        if (n, k) != (2, 2) or pos.count(".ends") != 1:
            raise ValueError("Review changed reset clamp topology")
        (d / "sensed.spice").write_text(pos.replace(".ends", "Vlow DVSS vlow 0\nVhigh vhigh DVDD 0\n.ends"))
        deck += [
            '.include "design.ngspice"',
            *[f'.lib "sm141064.ngspice" {k}{device}' for k in ("", "diode_", "res_", "moscap_", "mimcap_")],
            '.include "sensed.spice"',
            f".temp {temp}",
            f"Vdd core 0 {v}",
            f"Vio io 0 {v}",
            "Vgnd 0 gnd_io 0",
            "Rref ref 0 500",
            "Cref ref 0 50p",
            *downstream(channel, native, profile, series),
            f"Xpad io gnd_io rx 0 0 y core 0 {CELL}",
            f"Cload y 0 {loads[name]}p",
        ]
        if shunt:
            # Hypothetical 0402 at the existing 10k RN20.1 pad, including
            # the original 3.95 mm branch and a short local ground return.
            pull = native["graphs"]["MOD_reset_n"]["terminals"]["pull_down"]["node"]
            deck += [f"Rsh post_{pull} cap_a 0.1", "Lsh cap_a cap_b 1n", f"Csh cap_b 0 {shunt}p"]
        nodes = ["ref", "rx", "y"]
        thresholds = [
            (1.5,),
            tuple(v * f for f in (0.1, 0.3, 0.5, 0.7, 0.9)),
            tuple(v * f for f in (0.1, 0.3, 0.5, 0.7, 0.9)),
        ]
    traces = " ".join(f"v({x})" for x in nodes)
    if host:
        traces += " i(v.xreceiver.vmeasgc0)"
    else:
        traces += " i(v.xpad.vlow) i(v.xpad.vhigh) i(vio) i(vgnd)"
    deck += [
        ".options reltol=1e-4 abstol=1e-12 vntol=1e-6",
        f".save {traces}",
        ".control",
        "set wr_singlescale",
        "set wr_vecnames",
        "set numdgt=13",
        f"tran {step}p 95n 0 {step}p",
        f"wrdata wave.dat {traces}",
        "quit",
        ".endc",
        ".end",
        "",
    ]
    (d / "deck.cir").write_text("\n".join(deck))
    solver = "ngspice" if host else work / "diagnostic/bin/ngspice"
    command([solver, "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"], d / "sim.log", cwd=d)
    log = (d / "sim.log").read_text()
    if "aborted" in log.lower() or "error:" in log.lower():
        raise ValueError("Check " + str(d / "sim.log"))
    waves = np.loadtxt(d / "wave.dat", skiprows=1)
    if (
        waves.shape[1] != (5 if host else 8)
        or not np.isfinite(waves).all()
        or waves[-1, 0] < 94.99e-9
        or np.any(np.diff(waves[:, 0]) <= 0)
    ):
        raise ValueError("Bad waveform " + str(d))
    t = waves[:, 0] * 1e9
    out = {"case": list(case), "rows": []}
    for edge, start in [("rise", 15), ("fall", 55)]:
        events = {}
        for j, (node, levels) in enumerate(zip(nodes, thresholds), 1):
            sig = waves[:, j]
            hits = []
            for level in levels:
                ix = np.flatnonzero(np.diff((sig >= level).astype(int)))
                ts = t[ix] + (t[ix + 1] - t[ix]) * (level - sig[ix]) / (sig[ix + 1] - sig[ix])
                hits.append(ts[(ts > start) & (ts <= start + 40)].tolist())
            events[node] = hits
        if len(events["ref"][0]) != 1:
            raise ValueError("Reference recrossing " + str(d))
        origin = events["ref"][0][0]
        target = events["rx"][1] if host else events["y"][2]
        counted = (events["rx"], events[nodes[2]]) if host else (events["rx"][1:4], events["y"][1:4])
        row = {
            "edge": edge,
            "events_ns": events,
            "early_ns": min(target) - origin,
            "late_ns": max(target) - origin,
            "threshold_recrossing": any(len(hit) != 1 for node in counted for hit in node),
        }
        if host:
            row["u8_slew_0p8_2p0_ns"] = abs(events["rx"][2][0] - events["rx"][0][0])
        else:
            for n, key2 in [("rx", "pad"), ("y", "y")]:
                for a, b, tag in [(0, 4, "10_90"), (1, 3, "30_70")]:
                    row[key2 + "_slew_" + tag + "_ns"] = abs(events[n][b][0] - events[n][a][0])
        out["rows"].append(row)
    out["extrema_v"] = {n: [float(s.min()), float(s.max())] for n, s in zip(nodes, waves[:, 1:].T)}
    if host:
        out["clamp_peak_ma"] = float(np.abs(waves[:, 4]).max() * 1000)
    else:
        out["clamp_and_rail_peak_ma"] = {
            k: float(1000 * np.max(waves[:, i]))
            for i, k in enumerate(("input_diode_low", "input_diode_high", "dvdd_sink", "dvss_supply"), 4)
        }
        out["outside_rail_v"] = [float(max(0, -waves[:, 2].min())), float(max(0, waves[:, 2].max() - v))]
    save(d / "result.json", out)
    return out


def solver(work):
    """Restore the isolated sidewall-charge diagnostic from project history."""
    import shutil

    result = work / "solver-qa/review.json"
    if result.is_file():
        qa = read(result)
        if qa["status"] != "passed_diagnostic":
            raise ValueError("Use a fresh --out directory for diagnostic solver QA")
        checked_hashes(qa["source_sha256"])
        checked_hashes(
            {
                str(work / "diagnostic/bin/ngspice"): qa["binaries"]["patched"]["sha256"],
                shutil.which("ngspice"): qa["binaries"]["baseline"]["sha256"],
            }
        )
        return
    parts = {
        "pad_solver.nix": "04bbc0a55a39421674ac956399b8632e4cbab96a4c8d2f0ba5e4f55911160ed8",
        "patches/ngspice-46-sidewall-charge.patch": "bf8e0c90d33840275997461547e8603523bc025e9db2f0495ff06e9fbdbcefd5",
        "pad_solver_qa.py": "bcf7858a9f04ea2384f57ee52bc8963b0df5b6520c6b01cab3245ffbb52efef8",
    }
    for name, digest in parts.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(reviewed_source(name))
        checked_hashes({str(path): digest})
        if name.endswith(".nix"):
            s = (
                path.read_text()
                .replace('== "46"', '== "47"')
                .replace("toString ../../..", json.dumps(str(ROOT)))
            )
            path.write_text(s)
        if name.endswith(".py"):
            s = path.read_text().replace("ROOT = HERE.parents[2]", f"ROOT = Path({str(ROOT)!r})")
            s = s.replace("ROOT / 'gf180mcu/gf180mcuD'", f"Path({str(PDK)!r})")
            path.write_text(s.replace("ngspice-46\\b", "ngspice-47\\b").replace("ngspice46", "ngspice47"))
    command(
        ["nix", "build", "--impure", "--out-link", work / "diagnostic", "--file", work / "pad_solver.nix"],
        work / "nix-build.log",
    )
    command(
        [
            sys.executable,
            work / "pad_solver_qa.py",
            "--baseline",
            shutil.which("ngspice"),
            "--patched",
            work / "diagnostic/bin/ngspice",
            "--output",
            work / "solver-qa",
        ],
        work / "solver-qa.log",
    )


def pex(work, gds):
    sys.path.insert(0, str(ROOT / "hardware/targets/gf180-asic/profile2-fp32"))
    import pad_pex

    d = work / "pex"
    d.mkdir(exist_ok=True)
    pad_pex.extract(gds, PDK.resolve(), d, pad_name=CELL)
    save(work / "pex.json", {"gds_sha256": sha(gds), "pex_sha256": sha(d / "norm-pex.spice"), "lvs": "unique"})


def summarize(work, build, gds, native, model, loads, series, cross=False, shunt=0):
    import shutil
    from itertools import product

    import numpy as np

    solver = work / "diagnostic/bin/ngspice"
    qa = read(work / "solver-qa/review.json")
    if qa["status"] != "passed_diagnostic" or sha(solver) != qa["binaries"]["patched"]["sha256"]:
        raise ValueError("Check ngspice sidewall correction before using PEX results")
    checked_hashes({str(PDK / name): digest for name, digest in qa["models_sha256"].items()})
    checked_hashes({shutil.which("ngspice"): qa["binaries"]["baseline"]["sha256"]})
    sys.path.insert(0, str(ROOT / "hardware/targets/gf180-asic/profile2-fp32"))
    from implement import routed_layout

    layout = routed_layout(build)
    netlist = layout / "chip_top.nl.v"
    net_text = netlist.read_text()
    pad = re.search(
        r"gf180mcu_ocd_io__in_c rst_n_pad \(\.PAD\(rst_n_PAD\),\s*\.PD\((\w+)\),\s*\.PU\((\w+)\),", net_text
    )
    if not pad or any(
        not re.search(r"__tiel_\d+ \w+ \(\.ZERO\(" + net + r"\)\);", net_text) for net in pad.groups()
    ):
        raise ValueError("Review reset pad type or pulls")
    paths = [
        netlist,
        HERE / "config.json",
        Path(__file__),
        work / "native.json",
        work / "loads.json",
        work / "pex.json",
        work / "channel.py",
        work / "ibis.py",
        gds,
        work / "pex/norm-pex.spice",
        work / "pex/norm-lvs.out",
        work / "solver-qa/review.json",
        layout / "chip_top.odb",
        *(layout / "signoff/spef" / (rc + ".spef") for rc in ("min", "nom", "max")),
    ]
    inputs = {str(path): sha(path) for path in paths}
    inputs.update(native["inputs"])
    for m in model.values():
        inputs[m["original_ibis_path"]] = m["original_ibis_sha256"]
        inputs[m["model_path"]] = m["model_sha256"]
    rows = []
    checks = []

    def compare(name, profile, side, r):
        def data(step):
            target = sim_dir(work, name, profile, side, r, step, shunt)
            d = read(target / "result.json")
            if d["case"] != [name, profile, side, r, step]:
                raise ValueError(f"Unexpected case at {target}")
            deck = (target / "deck.cir").read_text()
            key = (
                ("host", name.split("-")[-1])
                if side == "host"
                else ("out", {"ff": "max", "tt": "typ", "ss": "min"}[name.split("_")[1]])
            )
            if model[key]["model_path"] not in deck or f"tran {step}p 95n 0 {step}p" not in deck:
                raise ValueError(f"Stale driver or timestep at {target}")
            if side == "pad":
                if (
                    f"Cload y 0 {loads[name]}p" not in deck
                    or f"Rseries r_in resistor_r {max(0.001, float(r))}\n" not in deck
                ):
                    raise ValueError(f"Stale output load or termination at {target}")
                expected = [f"{shunt}p"] if shunt else []
                if re.findall(r"(?m)^Csh cap_b 0 (\S+)$", deck) != expected:
                    raise ValueError(f"Stale capacitor at {target}")
                # Record fixed interface thresholds separately from the
                # supply-relative 30/50/70% pin and internal Y screens.
                t, pin = np.loadtxt(target / "wave.dat", skiprows=1, usecols=(0, 2), unpack=True)
                inputs[str(target / "wave.dat")] = sha(target / "wave.dat")
                for row, start in zip(d["rows"], (15, 55)):
                    row["y_recrossing"] = any(len(h) != 1 for h in row["events_ns"]["y"][1:4])
                    edge = pin[(t > start * 1e-9) & (t <= (start + 40) * 1e-9)]
                    row["pin_crossings"] = {
                        str(v): int(np.count_nonzero(np.diff(edge >= v))) for v in (0.8, 1.5, 2.0)
                    }
            for f in ("deck.cir", "result.json"):
                inputs[str(target / f)] = sha(target / f)
            return d

        def completed(step):
            log = sim_dir(work, name, profile, side, r, step, shunt) / "sim.log"
            if "Timestep too small" not in log.read_text():
                return data(step)
            inputs[str(log)] = sha(log)
            return None

        a, b = refined_pair(completed)
        dt = max(
            abs(ra[k] - rb[k])
            for ra, rb in zip(a["rows"], b["rows"])
            for k in ra
            if k.endswith("_ns") and k != "events_ns"
        )
        dv = max(abs(x - y) for key in b["extrema_v"] for x, y in zip(a["extrema_v"][key], b["extrema_v"][key]))
        checks.append(
            {
                "coarse_fine_ps": [a["case"][-1], b["case"][-1]],
                "case": b["case"][:-1],
                "dt_ns": dt,
                "dv_v": dv,
                "stable_crossings": all(
                    x["threshold_recrossing"] == y["threshold_recrossing"]
                    and x.get("pin_crossings") == y.get("pin_crossings")
                    for x, y in zip(a["rows"], b["rows"])
                ),
            }
        )
        return b

    hosts = [compare("ag14-" + c, p, "host", 0) for c in ("min", "typ", "max") for p in PROFILE.values()]
    if cross:
        pads = {
            f"{c}/{p}": compare(c, p, "pad", series)
            for c in loads
            if c.startswith("max_")
            for p in PROFILE.values()
        }
    else:
        pads = {c: compare(c, PROFILE[c.split("_")[1]], "pad", series) for c in loads}
    for c, index in product(() if cross else loads, (0, 1)):
        h = [v["rows"][index] for v in hosts]
        pad = pads[c]["rows"][index]
        row = {
            "corner": c,
            "signal": "reset_n",
            "edge": pad["edge"],
            "pad_load_pf": loads[c],
            "early_ns": min(v["early_ns"] for v in h) + 1.0 + pad["early_ns"],
            "late_ns": max(v["late_ns"] for v in h) + 5.6 + pad["late_ns"],
            "threshold_recrossing": pad["y_recrossing"] or any(v["threshold_recrossing"] for v in h),
            "pin_screen_recrossing": pad["threshold_recrossing"]
            or any(n != 1 for n in pad["pin_crossings"].values()),
            **{k: pad[k] for k in ("pad_slew_10_90_ns", "y_slew_10_90_ns", "y_slew_30_70_ns")},
        }
        rows.append(row)
    accurate = all(c["dt_ns"] <= 0.02 and c["dv_v"] <= 0.02 and c["stable_crossings"] for c in checks)
    logic = not any(row["threshold_recrossing"] for case in hosts for row in case["rows"]) and not any(
        row["y_recrossing"] for case in pads.values() for row in case["rows"]
    )
    pins = all(
        not row["threshold_recrossing"] and all(n == 1 for n in row.get("pin_crossings", {}).values())
        for case in [*hosts, *pads.values()]
        for row in case["rows"]
    )
    pad_excursion = [max(case["outside_rail_v"][i] for case in pads.values()) for i in (0, 1)]
    peak = {
        key: max(case["clamp_and_rail_peak_ma"][key] for case in pads.values())
        for key in next(iter(pads.values()))["clamp_and_rail_peak_ma"]
    }
    u8_clamp = max(case["clamp_peak_ma"] for case in hosts)
    u8_extrema = [fn(case["extrema_v"]["rx"][i] for case in hosts) for i, fn in enumerate((min, max))]
    electrical = max(pad_excursion) <= 0.30 and u8_clamp <= 50 and u8_extrema[1] <= 5.5
    status = "PASS" if accurate and logic and pins and electrical else "REVIEW"
    obj = {
        "status": status,
        "passive_sensitivity": cross,
        "electrical_screen": {
            "pass": electrical,
            "pad_below_above_rail_v": pad_excursion,
            "pad_clamp_and_rail_peak_ma": peak,
            "u8_pin_min_max_v": u8_extrema,
            "u8_negative_clamp_peak_ma": u8_clamp,
            "basis": "SN74LVC541A sections 5.1 note 2 and 5.3, 50 mA negative clamp and 5.5 V positive input. Pad ±0.30 V is a conservative screen, not a qualified 3.3 V transient rating. Rail probes include displacement and switching current.",
        },
        "R67_ohm": series,
        "shunt_pf": shunt,
        "shunt_location": "RN20.1 to ground, 10k retained, estimated 0.1 ohm ESR / 1 nH ESL" if shunt else None,
        "as_routed": not shunt and series == float(native["R67"]),
        "reference": "AG14 IBIS 1.65 V native fixture to U8 pin 7 1.5 V, LVC541A 1.0–5.6 ns, U8 pin 13 1.5 V native fixture to in_c Y half supply",
        "host_ibis_sha256": model["host", "typ"]["original_ibis_sha256"],
        "ngspice": {"host": sha(shutil.which("ngspice")), "pad": sha(solver)},
        "limits": [
            "300 mm single-line ribbon and estimated KR260 carrier. Connector, via, coupling and bond parasitics are sensitivities.",
            "Fixed ideal supplies. C-only GDS pad extraction with lumped routed load. No power ramp, adjacent aggressors, or slow-input buffer propagation model.",
            "Three host model corners crossed with three passive profiles. ASIC timing uses paired TI/passive and device speed profiles. Separate sensitivity crosses those passive profiles at maximum extracted RC.",
        ],
        "rows": rows,
        "host": hosts,
        "pad": pads,
        "numerical": checks,
        "numerical_pass": accurate,
        "logic_monotone": logic,
        "pin_screen_monotone": pins,
        "logic_scope": "U8 input pin and die at 0.8/1.5/2.0 V, ASIC Y at 30/50/70%. The separate pad-pin screen checks 0.8/1.5/2.0 V and 30/50/70%. Check status before accepting the assembly.",
        "inputs": inputs,
    }
    checked_hashes(inputs)
    report = work / ("summary.json" if obj["as_routed"] else f"summary-R{series}.json")
    if cross:
        report = work / f"sensitivity-R{series}.json"
    if shunt:
        report = report.with_name(f"{report.stem}-C{shunt}pF.json")
    save(report, obj)
    print(
        status,
        report,
        "peak time/voltage change",
        max(r["dt_ns"] for r in checks),
        max(r["dv_v"] for r in checks),
    )
    if not (accurate and logic):
        raise SystemExit("Review threshold crossings or refine timestep before timing composition")


def simulate(work, build, channel, model, gds, series, report_only, cross, shunt):
    native = read(work / "native.json")
    checked_hashes(native["inputs"])
    series = ohms(native["R67"]) if series is None else series
    receipt = read(work / "pex.json")
    checked_hashes({str(gds): receipt["gds_sha256"], str(work / "pex/norm-pex.spice"): receipt["pex_sha256"]})
    if (
        receipt["lvs"] != "unique"
        or "Final result: Circuits match uniquely." not in (work / "pex/norm-lvs.out").read_text()
    ):
        raise ValueError("Reset pad LVS failed")
    if report_only:
        return summarize(work, build, gds, native, model, read(work / "loads.json"), series, cross, shunt)
    loads = read(work / "loads.json") if cross else query(work, build)
    if not cross:
        save(work / "loads.json", loads)
    if cross:
        # Hold each TI driver at its ASIC rail and vary the passives.
        cases = [
            (n, p, "pad", series)
            for n in loads
            if n.startswith("max_")
            for p in PROFILE.values()
            if p != PROFILE[n.split("_")[1]]
        ]
    else:
        cases = [("ag14-" + c, p, "host", 0) for c in ("min", "typ", "max") for p in PROFILE.values()]
        cases += [(n, PROFILE[n.split("_")[1]], "pad", series) for n in loads]

    def solve(case):
        def attempt(step):
            try:
                return run_case(work, channel, native, model, loads, (*case, step), shunt)
            except ValueError:
                log = sim_dir(work, *case, step, shunt) / "sim.log"
                if not log.exists() or "Timestep too small" not in log.read_text():
                    raise
                return None

        return refined_pair(attempt)

    with ThreadPoolExecutor(5) as pool:
        for pair in pool.map(solve, cases):
            for r in pair:
                print(
                    r["case"],
                    [(round(q["late_ns"], 3), q["threshold_recrossing"]) for q in r["rows"]],
                    flush=True,
                )

    summarize(work, build, gds, native, model, loads, series, cross, shunt)


def ohms(text):
    import math

    v = float(text)
    if not math.isfinite(v) or v < 0:
        raise argparse.ArgumentTypeError("R67 must be finite and nonnegative")
    return int(v) if v.is_integer() else v


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["extract", "simulate", "models", "solver", "pex", "report"])
    parser.add_argument(
        "--cross-passives",
        action="store_true",
        help="Add the other six max-RC passive combinations after a paired run",
    )
    parser.add_argument(
        "--shunt-pf",
        type=int,
        choices=[0, 10, 15],
        default=0,
        help="Add capacitance at RN20.1 for sensitivity only",
    )
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--host", type=Path, help="Vivado host.ibs for the new bridge")
    parser.add_argument("--build", type=Path, default=BUILD)
    parser.add_argument("--ti-archive", type=Path)
    parser.add_argument(
        "--gds", type=Path, default=PREVIOUS / "physical/backend-final/final/gds/chip_top.gds"
    )
    parser.add_argument(
        "--series",
        type=ohms,
        help="Override R67 for sensitivity tests only",
    )
    args = parser.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if args.action == "extract":
        return extract(work)
    if args.action == "solver":
        return solver(work)
    if args.action == "pex":
        return pex(work, args.gds.resolve())
    host = args.host
    if host is None:
        rev = read(PREVIOUS / "guard/link/bridge-review.json")
        host = Path(rev["route"]) / "host.ibs"
        checked_hashes({str(host): rev["route_sha256"]["host.ibs"]})
    channel, model = models(work, host.resolve(), args.ti_archive or work / "scem198.zip")
    if args.action in ("simulate", "report"):
        simulate(
            work,
            args.build.resolve(),
            channel,
            model,
            args.gds.resolve(),
            args.series,
            args.action == "report",
            args.cross_passives,
            args.shunt_pf,
        )


if __name__ == "__main__":
    main()
