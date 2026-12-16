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

BUILD = ROOT / os.environ.get("POWER_BUILD", "build/asic/shohin")
LAYOUT = ROOT / (os.environ.get("POWER_LAYOUT") or ir.routed_layout(BUILD))
GDS = LAYOUT.parent / "backend-final/final/gds/chip_top.gds"
WORK = OUT = (ROOT / (os.environ.get("POWER_OUT") or f"build/verification/electrical/power/{BUILD.name}")).resolve()
MODELS = WORK / "models"
BASE = OUT / "captures"
ir.SRAM_PROFILES = WORK / "profiles"
ir.power_caps.ARCHIVE = ir.SRAM_PROFILES / "replay.tar.gz"
if not WORK.is_relative_to(ROOT):
    ir.power_caps.ROOT = WORK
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
    feeds = ir.die_feeds(LAYOUT)[rail]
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
        i[:, ir.MACROS] = ir.recorded_currents(
            report["sram_commands"],
            report["timing"],
            meta["profile"],
            meta["skew_bound"],
            phase_t * 1e9,
        )
        np.savez_compressed(
            dest / f"current-{index}.npz",
            values=i[:, [*range(ir.N, ir.N + 16), *range(ports.index("logic"), len(ports))]],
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
    assert ir.board_model()["matrix_sha256"] == r["board_matrix_sha256"]

    # Bind the extraction to the actual routed feed positions and CoB drawing.
    assert ir.FINGERS == tuple(r["bond_wires"]["cob_fingers"])
    np.testing.assert_allclose(ir.land_wires(LAYOUT), r["bond_wires"]["drawn_ends_mm"],rtol=0,atol=1e-9)
    tree = power_activity.measure_clocks(src / "busy.vcd")
    print(case, "building routed response", flush=True)
    v = mesh(case, r, tree, "VDD")
    g = mesh(case, r, tree, "VSS")
    assert v.n == r["vdd_nodes"] and g.n == r["vss_nodes"]
    hv, hg = ir.local_response(v, g)
    caps = r["capacitance"]
    c = np.zeros(v.P)
    c[ir.MACROS] = caps["sram_nf"] * 1e-9 / 16
    for k, (x, y, _) in enumerate(v.zone_nodes, ir.N+16):
        c[k] = (caps["zone_logic_nf"][x][y] + caps["zone_fill_nf"][x][y]) * 1e-9
    assert np.isclose(c.sum() * 1e9, r["transient_cases"][0]["c_total_nf"])
    sizes = [len(s) for s in v.sram_groups.values()]
    np.savez(
        dest / "mesh-5.npz",
        gv=v.G_red,
        gg=g.G_red,
        hv=hv,
        hg=hg,
        c=c,
        labels=v.port_labels,
        xy=v.xy[v.probes],
        sizes=sizes,
    )
    # The archived coupled solver keeps 3 feeds and allocates the other
    # two ports after the logic. Eliminate only the two extra feeds when
    # constructing its baseline, before reconnecting them in the full solve.
    assert ir.N == 5 and v.port_labels[:5] == ["feed_"+axis for axis in ir.AXES]
    keep = [0,1,2,*range(ir.N, v.P)]
    extra = [3,4]
    legacy = {}
    for side,grid,h in (('v',v,hv),('g',g,hg)):
        permute = keep+extra
        m = grid.G_red[np.ix_(permute,permute)]
        a,b,d = m[:-2,:-2], m[:-2,-2:], m[-2:,-2:]
        reduced = a - b @ np.linalg.solve(d,b.T)
        assert abs(reduced.sum(axis=0)).max()<1e-7
        np.testing.assert_allclose(np.linalg.inv(reduced[1:,1:]),
                                   np.linalg.inv(m[1:,1:])[:-2,:-2],atol=1e-7)
        np.savez(dest / f"extra-{side}.npz", G=m, h=h[:,extra])
        legacy["g"+side]=reduced
        legacy["h"+side]=h[:,keep]
    np.savez(dest/"mesh.npz", **legacy, c=c[keep], labels=np.asarray(v.port_labels)[keep],
             xy=v.xy[v.probes],sizes=sizes)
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
