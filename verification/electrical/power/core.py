"""Build the routed core response and five-cycle current trace from a completed IR run."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
FLOW = ROOT / "hardware/targets/gf180-asic/profile2-fp32"
sys.path.insert(0, str(FLOW))
import transient_ir_check as ir
from power_grid import power_activity, power_registers

REFERENCE = ROOT / "build/asic/profile2-fanout/candidate"
FRESH = os.environ.get("POWER_BUILD", "")
LAYOUT = ir.routed_layout(ROOT / FRESH) if FRESH else REFERENCE
if os.environ.get("POWER_LAYOUT"):
    LAYOUT = ROOT / os.environ["POWER_LAYOUT"]
GDS = LAYOUT.parent / "backend-final/final/gds/chip_top.gds"
PRIOR = ROOT / "build/verification/closure-dec5/power"
IO = ROOT / "build/verification/io-dec7"
WORK = ROOT / "build/verification/tapeout-dec7/power"
MODELS = WORK.parent / "io/models"
OUT = WORK / LAYOUT.parent.name if FRESH else WORK
if os.environ.get("POWER_OUT"):
    WORK = OUT = (ROOT / os.environ["POWER_OUT"]).resolve()
    MODELS = WORK / "models"
if FRESH:
    # Reuse the production equations with the checked portable waveform inputs.
    ir.SRAM_PROFILES = WORK / "profiles"
    ir.power_caps.ARCHIVE = ir.SRAM_PROFILES / "replay.tar.gz"
    if not WORK.is_relative_to(ROOT):
        ir.power_caps.ROOT = WORK
BASE = OUT / "captures" if FRESH else PRIOR
PDK = ROOT / "artifacts/pdk-18519922/gf180mcuD"
# The register and SRAM templates place the median rising edge 10 ns
# inside each 40 ns window. The digital event list starts at that rise.
RISE_NS = 10.0


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def mesh(case, report, trace, rail):
    feeds = ir.VDD_FEEDS if rail == "VDD" else ir.VSS_FEEDS
    return ir.ExactPdnMesh(
        BASE / case / f"{rail}-grid.spice",
        feeds,
        report["metal_r_scale"],
        *report["grid"],
        LAYOUT,
        trace,
        report["capacitance"],
    )


def currents(case, report, dest, ports, step):
    """Same charge, timing, phase masks and pulse widths as transient_ir_check.py."""
    edges = report["logic_edges"]
    name = "high-activity"
    count = 40000 // step
    phase_t = np.arange(count) * step * 1e-12
    activity = {name: power_activity.measure_clocks(BASE / case / "high-activity.vcd")}
    ramp = dest / "clock-arrivals"
    ramp.mkdir(exist_ok=True)
    fn = "nom_tt_025C_3v30.log"
    (ramp / fn).write_bytes((BASE / case / "clock-arrivals" / fn).read_bytes())
    info, reg = power_registers.estimate(dest, LAYOUT, step, activity, PDK)
    assert np.isclose(
        info[name]["internal_mw"], report["registers"][name]["internal_mw"]
    )
    i = np.zeros((count * 5, len(ports)))
    for domain, edge, delay, mw in edges["clocks"][name + "_bins_mw"]:
        pulse = ir.gaussian_pulse(
            phase_t, (RISE_NS + delay) * 1e-9, 0.60e-9, mw * 1e-3 * 40e-9 / 3.3
        )
        i[:, ports.index("clock:" + domain)] += np.outer(
            activity[name]["enable"][domain][edge], pulse
        ).ravel()
    for domain, wave in reg[name].items():
        i[:, ports.index("registers:" + domain)] = wave
    for offset, weight in edges[name]:
        phase = (phase_t - (RISE_NS + offset) * 1e-9 + 20e-9) % 40e-9 - 20e-9
        pulse = np.exp(
            -4 * np.log(2) * (phase / (0.7e-9 if offset >= 23 else 0.8e-9)) ** 2
        )
        i[:, ports.index("logic")] += np.tile(
            pulse
            * (
                weight
                * edges["peak_mw"]
                * 1e-3
                * 40e-9
                / 3.3
                / (pulse.sum() * step * 1e-12)
            ),
            5,
        )
    i *= report["core_current_scale"]
    assert np.isclose(i.sum(axis=1).mean() * 3300, report["modeled_core_mW"][name])
    for index, meta in enumerate(report["transient_cases"]):
        i[:, 3:19] = ir.recorded_currents(
            report["sram_commands"],
            report["timing"],
            meta["profile"],
            meta["skew_bound"],
            phase_t * 1e9,
        )
        np.savez_compressed(
            dest / f"current-{index}.npz",
            values=i[:, [*range(3, 19), *range(ports.index("logic"), len(ports))]],
        )
    print(case, "registered currents validated", flush=True)


def prepare(case, dest):
    src = BASE / case
    dest.mkdir(parents=True, exist_ok=True)
    r = read(src / "transient-ir-report.json")
    assert digest(LAYOUT / "chip_top.pnl.v") == r["netlist_sha256"]
    assert digest(LAYOUT / "chip_top.def") == r["capacitance"]["def_sha256"]
    assert digest(src / "busy.vcd") == r["vcd_sha256"]
    assert (
        r["metal_r_scale"] == 1.28
        and r["step_ps"] == 5
        and r["core_current_scale"] == 1.1
    )
    if FRESH:
        assert ir.board_model()["matrix_sha256"] == r["board_matrix_sha256"]
    else:
        pre = BASE / "run-input-board.json"
        assert digest(pre) == r["board_matrix_sha256"]
        assert read(pre)["meshes"] == ir.board_model()["meshes"]

    def pads(layout):
        # PLACED vs FIXED has no electrical effect. Verify the exact geometry,
        # orientation, master and every functional pad name instead.
        raw = re.findall(
            r"- (\S+) gf180mcu_ocd_io__(\w+) \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+) ;",
            (layout / "chip_top.def").read_text().replace(chr(92), ""),
        )
        return sorted(
            (n if not n.startswith("IO_") else "", c, u, v, o) for n, c, u, v, o in raw
        )

    assert (
        hashlib.sha256(json.dumps(pads(LAYOUT)).encode()).hexdigest()
        == "ffd5db2db2ec779b8d39f13dc6c55ce5590caf1b9801e77b9276cbb23f1d47d9"
    ), "re-extract I/O ring and bonds"
    tree = power_activity.measure_clocks(src / "busy.vcd")
    print(case, "building routed response", flush=True)
    v = mesh(case, r, tree, "VDD")
    g = mesh(case, r, tree, "VSS")
    assert v.n == r["vdd_nodes"] and g.n == r["vss_nodes"]
    hv, hg = ir.local_response(v, g)
    caps = r["capacitance"]
    c = np.zeros(v.P)
    c[3:19] = caps["sram_nf"] * 1e-9 / 16
    for k, (x, y, _) in enumerate(v.zone_nodes, 19):
        c[k] = (caps["zone_logic_nf"][x][y] + caps["zone_fill_nf"][x][y]) * 1e-9
    assert np.isclose(c.sum() * 1e9, r["transient_cases"][0]["c_total_nf"])
    sizes = [len(s) for s in v.sram_groups.values()]
    np.savez(
        dest / "mesh.npz",
        gv=v.G_red,
        gg=g.G_red,
        hv=hv,
        hg=hg,
        c=c,
        labels=v.port_labels,
        xy=v.xy[v.probes],
        sizes=sizes,
    )
    print("nodes", v.n, g.n, "probes", len(v.probes), "ports", v.P, flush=True)
    currents(case, r, dest, v.port_labels, 5)
    files = [
        LAYOUT / "chip_top.pnl.v",
        LAYOUT / "chip_top.def",
        *([GDS] if GDS.exists() else []),
        *[
            src / n
            for n in (
                "VDD-grid.spice",
                "VSS-grid.spice",
                "busy.vcd",
                "high-activity.vcd",
                "transient-ir-report.json",
            )
        ],
    ]
    write(dest / "inputs.json", {os.path.relpath(p, ROOT): digest(p) for p in files})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+")
    for case in parser.parse_args().cases:
        prepare(case, OUT / case)
