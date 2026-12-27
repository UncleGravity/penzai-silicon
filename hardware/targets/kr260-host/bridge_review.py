"""Replace the retained host timing legs with a routed Penzai bridge.

Keep the Rev 3 chip replay and channel sensitivities fixed. Native times from
Vivado already include static MMCM phases. Both hosts sample at base +7.5 ns.
"""

import argparse
import array
import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from duty_review import CLOCK_REPORTS, ROOT, clock_edges, datasheet, table, text, verify_io

RELEASE = ROOT / "artifacts/releases/sherry-2026-11-27"


def read(path):
    return json.loads(path.read_text())


def exported_image(directory, penzai):
    """Match a bitstream build to its live sources and Bootgen export."""
    sys.path.insert(0, str(ROOT / "verification/boards/legacy/link"))
    from compare import bit_payload

    manifest = {r["key"]: r["value"] for r in table(directory / "manifest.tsv")}
    sources = directory / "source_files.tsv"
    if (manifest["target"], manifest["variant"], manifest["status"], manifest["build_intent"]) != (
        "asic-bridge", "f100", "vivado_pass", "bitstream"
    ) or sha256(sources.read_bytes()).hexdigest() != manifest["source_sha256"]:
        raise ValueError("Unexpected Vivado build or stale source manifest")
    inputs = {r["path"]: r["sha256"] for r in table(sources)}
    if not {"axi_asic_bridge.sv", "kr260_asic_bridge_top.v", "stream_link_host.sv"} <= {Path(k).name for k in inputs}:
        raise ValueError("Missing bridge RTL from source manifest")
    for relative, expected in inputs.items():
        if sha256((penzai / "fpga/build" / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Bridge input changed since implementation: {relative}")
    bit = directory / "penzai-asic-bridge-f100.bit"
    data = bit_payload(bit.read_bytes())
    words = array.array("I", data)
    words.byteswap()
    if words.itemsize != 4 or words.tobytes() != bit.with_suffix(".bit.bin").read_bytes():
        raise ValueError("Bootgen payload differs from the routed configuration")
    return {"manifest": manifest, "checked_sources": len(inputs), "configuration_sha256": sha256(data).hexdigest(),
            "matching_boot_image": True}


def check_route(directory):
    route = text(directory / "route.rpt")
    routed, complete, errors = (int(re.search(rf"# of {k}\.+\s*:\s*(\d+)", route)[1])
                                for k in ("routable nets", "fully routed nets", "nets with routing errors"))
    if routed <= 0 or complete != routed or errors or not re.search(r"Checks found:\s+0\b", text(directory / "drc.rpt")):
        raise ValueError("Routed bridge failed routing or DRC")
    shifted = text(directory / "shifted.rpt")
    if ("All user specified timing constraints are met." not in shifted
            or "checking unconstrained_internal_endpoints (0)" not in shifted
            or "checking no_clock (0)" not in shifted):
        raise ValueError("Incomplete or failing internal timing with the sampler shift")
    files = [directory / name for name in ("host.ibs", "routed.dcp", "shifted.rpt", "sampler-timing.tsv")]
    files.extend(directory / name for name in ("launch-topology.tsv", *sorted(CLOCK_REPORTS)))
    bit = directory / "penzai-asic-bridge-f100.bit"
    xsa = bit.with_suffix(".xsa")
    if bit.exists() or xsa.exists():
        with ZipFile(xsa) as z:
            if [z.read(n) for n in z.namelist() if n.endswith(".bit")] != [bit.read_bytes()]:
                raise ValueError("XSA and standalone bitstream differ")
        files.extend([bit, xsa])
        boot = bit.with_suffix(".bit.bin")
        if boot.exists():
            files.append(boot)
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in files}


def boundary(directory, reference, *, legacy_irq_input=False):
    timings = table(directory / "sampler-timing.tsv")
    clocks = timings[0]
    base, sample = clocks["base"], clocks["sample"]
    if len(timings) != 4 or {(t["from"], t["to"], t["delay"]) for t in timings} != {
            (src, dst, delay) for src, dst in ((base, sample), (sample, base)) for delay in ("min", "max")}:
        raise ValueError("Missing sampler timing checks")
    if not all(float(t["slack_ns"]) >= 0 for t in timings):
        raise ValueError("Failed +2.5 ns dynamic shift check")
    verify_io(directory, reference["io_equivalence"]["exact_properties"], legacy_irq_input=legacy_irq_input)
    edges = clock_edges(directory, hierarchy="u_host", branch_clocks=clocks)
    data = datasheet(directory, text(directory / "datasheet.rpt"), primary=base, sample=sample, edges=edges)
    return data, edges, timings


def compose(replay, data, edges, reference):
    # Compare at the same host process corner. The nominal 3 ns extension
    # has already been removed from both sets of falling-edge reports.
    old = {(r["signal"], r["host_corner"]): r for name in ("host_forward", "host_returns") for r in reference[name]}
    new = {(r["port"], r["corner"]): r for name in ("forward_ports_by_corner", "return_ports_by_corner") for r in data[name]}
    if set(old) != set(new) or len(old) != 88:
        raise ValueError("Expected 44 synchronous signals at both host corners")
    def edge_delta(edge, corner, bound):
        def arrival(rows):
            return next(r[bound] for r in rows if r["edge"] == edge and r["corner"] == corner)
        return arrival(edges) - arrival(reference["raw_host_clock"])

    result = {}
    for mode in ("steady", "adjusted"):
        paths = read(replay / f"{mode}-paths.json")
        keys = {(r["name"], r["sig"], r["host"], r["edge"]) for r in paths}
        if (len(paths) != 1584 or len(keys) != 1584 or
                any(not math.isfinite(r[k]) for r in paths for k in ("setup", "hold"))):
            raise ValueError("Incomplete Rev 3 sensitivity replay")
        for r in paths:
            k = (r["sig"], r["host"])
            dmin = edge_delta("rise", r["host"], "min_or_hold_ns")
            dmax = edge_delta("rise", r["host"], "max_or_setup_ns")
            if r["direction"] == "forward":
                r["setup"] += dmin - (new[k]["max_or_setup_ns"] - old[k]["data_launch_max_ns"])
                r["hold"] += new[k]["min_or_hold_ns"] - old[k]["data_launch_min_ns"] - dmax
            else:
                r["setup"] -= dmax + new[k]["max_or_setup_ns"] - old[k]["native_setup_ns"]
                r["hold"] += dmin - (new[k]["min_or_hold_ns"] - old[k]["native_hold_ns"])
                r["native_setup"] = new[k]["max_or_setup_ns"]
                r["native_hold"] = new[k]["min_or_hold_ns"]
        summary = {}
        for direction in ("forward", "returns"):
            rows = [r for r in paths if r["direction"] == direction]
            summary[direction] = {"count": len(rows)}
            for metric in ("setup", "hold"):
                worst = min(rows, key=lambda r: r[metric])
                failed = [r for r in rows if r[metric] < 0]
                summary[direction][metric] = {"ns": worst[metric], "signal": worst["sig"], "edge": worst["edge"],
                                                   "corner": worst["name"], "host": worst["host"], "failures": len(failed)}
        result[mode] = summary
        (replay / f"bridge-{mode}-paths.json").write_text(json.dumps(paths, indent=2) + "\n")

    # A high pulse starts on the latest rise and ends on the earliest fall.
    # Recompute each host corner independently before taking the envelope.
    phase = read(RELEASE / "link/eco/composition.json")["clock_phase"]["rows"]
    widths = []
    for row in read(replay / "phase-review.json"):
        pvt = row["corner"].split("_")[1]
        a, b = ("rise", "fall") if row["phase"] == "high" else ("fall", "rise")
        old_width = {r["host_corner"]: r["minimum_clockY_width_ns"] for r in phase
                     if r["corner"] == pvt and r["phase"] == row["phase"]}
        for host, width in old_width.items():
            change = edge_delta(b, host, "min_or_hold_ns") - edge_delta(a, host, "max_or_setup_ns")
            margin = row["margin_after_1ns"] + width - min(old_width.values()) + change
            widths.append({"phase": row["phase"], "corner": row["corner"], "host": host, "margin_ns": margin})
    if len(widths) != 36:
        raise ValueError("Incomplete clock phase coverage")
    result["phase"] = {p: min((r for r in widths if r["phase"] == p), key=lambda r: r["margin_ns"])
                       for p in ("high", "low")}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--legacy-irq-input", action="store_true",
                        help="Review a historical input-only AB14 image for the original R80 board")
    parser.add_argument("--penzai", type=Path, help="Also check live source hashes and the exported boot image")
    parser.add_argument("--defer-reset-setup", action="store_true",
                        help="Report reset-inclusive return setup for subsequent polling_timing.py qualification")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled for the routed-clock audit")
    ref = read(RELEASE / "fpga/host-boundary.json")
    hashes = check_route(args.route)
    data, edges, timings = boundary(args.route, ref, legacy_irq_input=args.legacy_irq_input)
    reports = ["io.rpt", "datasheet.rpt"]
    if not args.legacy_irq_input:
        reports.append("irq-guard.tsv")
    hashes.update({name: sha256((args.route / name).read_bytes()).hexdigest() for name in reports})
    result = compose(args.replay, data, edges, ref)
    result["path_sha256"] = {
        name: sha256((args.replay / name).read_bytes()).hexdigest()
        for mode in ("steady", "adjusted") for name in (f"{mode}-paths.json", f"bridge-{mode}-paths.json")
    }
    result["reset_setup_pending"] = bool(
        args.defer_reset_setup and result["adjusted"]["returns"]["setup"]["failures"]
    )
    if args.penzai:
        result["export"] = exported_image(args.route, args.penzai)
    result.update(scope=__doc__, route=str(args.route.resolve()), route_sha256=hashes, sampler=timings, clock_edges=edges,
                  irq_mode="legacy_input" if args.legacy_irq_input else "polling_guard",
                  pin_count=54, sample_ns=7.5, caveat="Adjusted includes reset release. Steady requires four startup clocks. "
                  "Base channel waveforms only. Recheck the coupled ribbon and termination delays separately.")
    (args.replay / "bridge-review.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({name: result[name] for name in ("steady", "adjusted", "phase")}, indent=2))
    if any(metric["failures"] for mode in ("steady", "adjusted") for direction, r in result[mode].items()
           for k, metric in r.items() if k != "count"
           and not (args.defer_reset_setup and (mode, direction, k) == ("adjusted", "returns", "setup"))) or any(
            row["margin_ns"] < 0 for row in result["phase"].values()):
        raise SystemExit("Data timing, reset release or clock phase budget failed")
    if result["reset_setup_pending"]:
        print("RESET SETUP PENDING. Run polling_timing.py --controlled-release after reset checks.")


if __name__ == "__main__":
    main()
