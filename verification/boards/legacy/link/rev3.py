"""Replay 25 MHz timing against the retained November host and channel waveforms.

Restore and extract the fixtures as described in ../README.md. Supply the routed
ASIC SPEFs, the Rev 3 pad extraction (norm-pex.spice and flat-results.json) and a fresh output directory.
The reset-inclusive screen is diagnostic. Steady transfer assumes the host waits
for reset synchronization. IRQ, power, coupling and new FPGA routing are separate.
"""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path

import rev3_spice as spice
import rev3_sta as sta
from compare import canonical, check_polling_routes
from implement import DEFAULT_BUILD, routed_layout
from measure import save, sha

ROOT = sta.ROOT
RELEASE = ROOT / "artifacts/releases/sherry-2026-11-27"
ARCHIVE = RELEASE / "link/eco"
SCOPE = (
    "Conditional incremental timing screen with the November 27 exerciser, retained board channels, "
    "Rev 3 SPEF, schematic forward-load ratios and GDS-extracted return ramp deltas at ideal rails. "
    "New FPGA routing, D17–D19 RC branches, arbitrary ramp shapes and simultaneous switching require separate checks."
)


def read(path):
    return json.loads(path.read_text())


def inputs(build, pex, geometry, pdk):
    pinned = read(Path(__file__).with_name("retained-sherry.json"))
    native = read(geometry)
    if "HOST_guard" in native["motherboard_graphs"]:
        check_polling_routes(native)
    for key, digest in pinned["canonical_geometry_sha256"].items():
        if not key.endswith("_graphs") and canonical(native[key]) != digest:
            raise ValueError(f"Retained channel geometry changed at {key}")
    for key, file in [
        ("motherboard", "motherboard/kr260-motherboard.kicad_pcb"),
        ("module", "ecp5-module/ecp5-module.kicad_pcb"),
    ]:
        if sha(ROOT / "build/boards/fixtures" / file) != native[key + "_sha256"]:
            raise ValueError("Stale KiCad extraction. Re-extract the fixtures as described in verification/boards/legacy/README.md.")
    receipt = read(pex / "flat-results.json")
    if (sha(pdk / "libs.tech/ngspice/sm141064.ngspice") != receipt["corner_model_sha256"]
            or sha(pdk / "libs.ref/gf180mcu_ocd_io/spice/gf180mcu_ocd_io.spice") != receipt["reference_sha256"]):
        raise ValueError("Use the same device models and I/O cells as the verified pad extraction")
    if (
        not receipt["netgen"]
        or receipt["cell"] != "gf180mcu_ocd_io__bi_24t"
        or receipt["pex_sha256"] != sha(pex / "norm-pex.spice")
        or receipt["gds_sha256"] != sha(build / "backend-final/final/gds/chip_top.gds")
    ):
        raise ValueError("Pad extraction does not match the release GDS or lacks LVS")
    hashes = read(ROOT / "releases" / RELEASE.name / "inputs.json")
    for path in (
        "link/eco/composition.json",
        "link/eco/forward.json",
        "link/eco/returns.json",
        "link/eco/initial/released.json",
        "link/eco/transport.json",
        "fpga/host-boundary.json",
    ):
        if sha(RELEASE / path) != hashes[path]:
            raise ValueError(f"Unrecognized archived source {path}")
    sdc = (routed_layout(build) / "chip_top.sdc").read_text()
    match = re.search(r"create_clock -name link -period (\S+) -waveform \{(\S+) ([^}]+)\}", sdc)
    if not match or tuple(map(float, match.groups())) != (40.0, 0.0, 23.0):
        raise ValueError("Expected a 40 ns ASIC clock with a 23 ns high phase")
    return read(ARCHIVE / "composition.json")


def channel_deltas(cases, output):
    models = {}
    for case in cases:
        t = case["task"]
        for row in case["result"]["rows"]:
            edge = row["edge"]
            key = t["signal"], t["corner"], edge
            models.setdefault(key, []).append((row["early_ns"], row["late_ns"], output[t["id"]][edge]["delta_ns"]))
    if len(models) != 60 or any(len(a) != 2 for a in models.values()):
        raise ValueError("Missing return ramp endpoint")
    return models


def compose(name, comp, data, forward, models, host, transport):
    """Update retained margins and independently sum the corrected timing legs."""
    rc, pvt = name.split("_")[:2]
    clk = forward["link_clk", pvt][rc]["rise"]["delta_ns"]
    reserve = comp["engineering_reserve_ns"]
    for direction in ("forward", "returns"):
        for r in comp[direction]:
            if r["corner"] != pvt:
                continue
            sig, edge, corner, c = r["signal"], r["edge"], r["host_corner"], r["components"]
            mn, mx = (data[sig, edge, mode] for mode in ("min", "max"))
            row = {
                "name": name,
                "direction": direction,
                "host": corner,
                "sig": sig,
                "edge": edge,
                "minimum": mn,
                "maximum": mx,
            }
            if direction == "forward":
                diff = forward[sig, pvt][rc][edge]["delta_ns"] - clk
                setup = r["setup_ns"] + mx - c["latest_Y_relative_clockY_ns"] - diff
                hold = r["hold_ns"] - mn + c["earliest_next_Y_relative_clockY_ns"] + diff
                # Host data launches 20 ns into the 40 ns cycle, even though
                # the separately launched forwarded clock has a 23 ns high.
                su = 20 + c["clock_min_ns"] - c["data_max_ns"] + mx - diff - reserve
                ho = 20 + c["data_min_ns"] - c["clock_max_ns"] - mn + diff - reserve
            else:
                if sig.startswith("c2h_data["):
                    row["max_launch"] = data[sig, edge, "launch"]
                a = models[sig, pvt, edge]
                early, late = c["pad_channel_min_ns"], c["pad_channel_max_ns"]
                if abs(early - min(v[0] for v in a)) >= 1e-6 or abs(late - max(v[1] for v in a)) >= 1e-6:
                    raise ValueError(f"Return channel anchor mismatch on {sig} {pvt} {edge}")
                dmin = min(v[0] + v[2] for v in a) - early
                dmax = max(v[1] + v[2] for v in a) - late
                h, down = host[sig, corner], transport[sig, edge]
                setup = r["setup_ns"] + c["core_max_A_ns"] - mx - clk - dmax
                hold = r["hold_ns"] - c["core_min_A_ns"] + mn + clk + dmin
                # Independently sum the physical legs, retaining the original
                # 1 ns reserve, 0.25 ns phase guard and buffer limits.
                guard = reserve + comp["return_phase_guard_ns"]
                su = (
                    comp["period_ns"]
                    + comp["capture_ns"]
                    - c["clock_max_Y_ns"]
                    - clk
                    - mx
                    - late
                    - dmax
                    - h["native_setup_ns"]
                    - guard
                    - down["late_ns"]
                    - 5.6
                )
                ho = (
                    c["clock_min_Y_ns"]
                    + clk
                    + mn
                    + early
                    + dmin
                    - comp["capture_ns"]
                    - h["native_hold_ns"]
                    - guard
                    + down["early_ns"]
                    + 1.0
                )
                row.update(
                    delta_min=dmin,
                    delta_max=dmax,
                    original_core_max=c["core_max_A_ns"],
                    clk_shift=clk,
                    native_setup=h["native_setup_ns"],
                    channel_max=late + dmax,
                )
            if abs(su - setup) >= 1e-6 or abs(ho - hold) >= 1e-6:
                raise ValueError(f"Budget mismatch on {name} {sig} {edge}")
            row.update(setup=setup, hold=hold)
            yield row


def summarize(work, mode, paths, sample):
    if len(paths) != 1584:
        raise ValueError(f"Expected 1,584 timing cases, found {len(paths)}")
    condition = "Reset stable high at pad and both synchronizer flops" if mode == "steady" else "Includes reset release"
    summary = {"scope": SCOPE, "evaluations": len(paths), "sample_ns": sample, "condition": condition}
    for direction in ("forward", "returns"):
        rows = [r for r in paths if r["direction"] == direction]
        a, b = [min(rows, key=lambda r: r[key]) for key in ("setup", "hold")]
        summary[direction] = {
            "worst_setup": a,
            "worst_hold": b,
            "setup_failures": sum(r["setup"] < 0 for r in rows),
            "hold_failures": sum(r["hold"] < 0 for r in rows),
            "wires_with_negative_setup": sorted({r["sig"] for r in rows if r["setup"] < 0}),
        }
        if direction == "returns":
            summary["window_without_host_retiming_check_ns"] = [sample - a["setup"], sample + b["hold"]]
            summary["slow_setup_by_signal_ns"] = {
                s: min(r["setup"] for r in rows if r["sig"] == s) for s in sorted({r["sig"] for r in rows})
            }
        print(f"{mode} {direction} worst setup {a['setup']:.4f} ns, hold {b['hold']:.4f} ns")
    save(work / f"{mode}-link.json", summary)
    save(work / f"{mode}-paths.json", paths)
    return all(summary[d][k] == 0 for d in ("forward", "returns") for k in ("setup_failures", "hold_failures"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "artifacts/pdk-18519922")
    parser.add_argument("--geometry", type=Path, default=ROOT / "build/boards/geometry/native.json")
    parser.add_argument("--pad-pex", type=Path, default=ROOT / "build/asic/rev3-qualification/pad-pex")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build, pex, work = args.build.resolve(), args.pad_pex.resolve(), args.output.resolve()
    pdk = args.pdk_root.resolve() / "gf180mcuD"
    comp = inputs(build, pex, args.geometry, pdk)
    replay(build, pex, work, pdk, comp)
    layout = routed_layout(build)
    paths = [
        layout / "chip_top.odb", layout / "chip_top.sdc", layout / "chip_top.pnl.v",
        *(layout / "signoff/spef" / f"{rc}.spef" for rc in ("min", "nom", "max")),
        build / "backend-final/final/gds/chip_top.gds", pex / "flat-results.json",
        args.geometry, work / "phase-review.json", work / "steady-paths.json",
        work / "adjusted-paths.json",
        *(work / mode / name / "query.log" for mode in ("steady", "adjusted") for name in sta.CORNERS),
    ]
    save(work / "inputs.json", {str(p.resolve()): sha(p) for p in paths})


def replay(build, pex, work, pdk, comp):
    """Combine the selected layout with a verified pad model and channel data."""
    layout = routed_layout(build)
    reset = sta.reset_pins(layout / "chip_top.pnl.v")
    clock_pins = sta.clock_pins(layout / "chip_top.pnl.v")
    cfg = read(build / "resolved-config.json")
    host = {(r["signal"], r["host_corner"]): r for r in read(RELEASE / "fpga/host-boundary.json")["host_returns"]}
    transport = {
        (r["signal"], r["polarity"]): r
        for r in read(ARCHIVE / "transport.json")["rows"]
        if r["direction"] == "downstream"
    }
    loads = {r["pvt"][:2]: r["output_loads"]["external_pf"] for r in read(ARCHIVE / "initial/released.json")["corners"]}
    fwd, ret = read(ARCHIVE / "forward.json"), read(ARCHIVE / "returns.json")
    if any(source["status"] != "PASS_REFINED_CHANNEL_SENSITIVITY" for source in (fwd, ret)):
        raise ValueError("Retained channel checks did not pass")
    work.mkdir(parents=True)
    lib = spice.local_rails(pdk, work / "local_rails_io.spice")

    def script(name, forward=None, steady=False):
        rc, pvt = name.split("_")[:2]
        rows = [r for r in fwd["rows"] if r["corner"] == pvt]
        corr = {sig: forward[sig, pvt] for sig, _, _ in sta.INPUTS} if forward else {}
        return sta.setup(layout, cfg, name, loads[pvt], reset if steady else []) + sta.annotate(rows, corr, rc)

    print("Measuring 35 forward loads and 11 return ramps at each of nine corners", flush=True)
    with ThreadPoolExecutor(2) as pool:
        measurements = list(pool.map(lambda n: sta.board_loads(work / "board_loads" / n, script(n)), sta.CORNERS))
    caps, ramps = [{tuple(n.split("_")[:2]): m[i] for n, m in zip(sta.CORNERS, measurements)} for i in (0, 1)]
    print("Replaying 105 input loads and 60 return ramp cases in ngspice", flush=True)
    with ThreadPoolExecutor(4) as pool:
        forward = dict(pool.map(lambda r: spice.forward_delta(r, work, pdk, lib, caps), fwd["cases"]))
        output = dict(
            pool.map(lambda r: spice.return_delta(r, work, pdk, pex / "norm-pex.spice", loads, ramps), ret["cases"])
        )
    if len(forward) != 105 or len(output) != 60:
        raise ValueError("Incomplete pad sweeps")
    models = channel_deltas(ret["cases"], output)

    def run(name):
        rc, pvt = name.split("_")[:2]
        results = []
        for mode in ("adjusted", "steady"):
            body = script(name, forward, mode == "steady")
            data = sta.boundaries(work / mode / name, body)
            results.append(list(compose(name, comp, data, forward, models, host, transport)))
        phases = sta.phases(work / "phase" / name, body, name, forward["link_clk", pvt][rc], comp, clock_pins)
        print(f"{name} complete", flush=True)
        return (*results, phases)

    with ThreadPoolExecutor(2) as pool:
        adjusted, steady, phases = [list(chain.from_iterable(rows)) for rows in zip(*pool.map(run, sta.CORNERS))]
    save(work / "phase-review.json", phases)
    summarize(work, "adjusted", adjusted, comp["capture_ns"])
    passed = summarize(work, "steady", steady, comp["capture_ns"])
    for phase in ("high", "low"):
        margin = min(r["margin_after_1ns"] for r in phases if r["phase"] == phase)
        print(f"Minimum {phase} margin after 1 ns reserve {margin:.4f} ns")
        passed &= margin >= 0
    if not passed:
        raise SystemExit("Steady-state data or clock budget failed")


if __name__ == "__main__":
    main()
