"""Check one routed engineering candidate. This never authorizes fabrication."""

import argparse
import csv
import hashlib
import json
import math
import os
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "hardware/targets/gf180-asic/profile2-fp32"
CORNERS = {
    f"{r}_{p}"
    for r in ("min", "nom", "max")
    for p in ("ss_125C_3v00", "tt_025C_3v30", "ff_n40C_3v60")
}


def read(p):
    return json.loads(p.read_text())


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def replay_path(path, *, original, penzai):
    """Relocate a recorded path without reading or altering the original checkout."""
    path = Path(os.path.normpath(path))
    host = original.parent / "penzai"
    if path.is_relative_to(original):
        return ROOT / path.relative_to(original)
    if path.is_relative_to(host):
        return penzai / path.relative_to(host)
    return path


def check_inputs(inputs, expected=(), *, locate=Path):
    current = {locate(p).resolve(): value for p, value in inputs.items()}
    require(len(current) == len(inputs), "Ambiguous evidence paths")
    require(
        current and all(p.resolve() in current for p in expected),
        "Missing evidence inputs",
    )
    for path, value in current.items():
        require(sha(path) == value, f"File changed after review: {path}")


def check_host_route(host):
    route = Path(host["route"])
    clocks = {
        w["report"] for edge in host["clock_edges"] for w in edge["witnesses"].values()
    }
    require(len(clocks) == 16, "Incomplete bridge clock witnesses")
    check_inputs(
        {route / name: h for name, h in host["route_sha256"].items()},
        [route / name for name in ("launch-topology.tsv", *clocks)],
    )


def margins(report):
    rows = report["corners"]
    require(
        len(rows) == 9 and {r["corner"] for r in rows} == CORNERS,
        "Incomplete timing matrix",
    )
    worst = {}
    for key in ("setup_slack_ns", "hold_slack_ns"):
        require(all(math.isfinite(r[key]) for r in rows), f"Invalid {key}")
        worst[key] = min(r[key] for r in rows)
    return worst


def return_review(channel, evidence, *, locate=Path):
    """Keep the raw screen visible even when reset-only launch paths qualify."""
    if channel["raw_all_paths_passed"] is True:
        return
    release = channel["controlled_release"]
    require(
        channel["raw_all_paths_passed"] is False
        and release
        and release["passed"] is True
        and release["diagnostic_failures"] > 0
        and set(release["bits"])
        and set(release["bits"]) <= {0, 4, 5, 6, 7}
        and (7 not in release["bits"] or bool(release.get("direct_bit7_mask")))
        and math.isfinite(release["minimum_settling_ns"])
        and release["minimum_settling_ns"] >= 0,
        "Unqualified negative return setup",
    )
    check_inputs(
        channel["inputs"],
        [
            evidence / "reset/as-routed/reset.json",
            evidence / "reset/as-routed/controlled-assertion.json",
            evidence / "gates/reset/stop/stop.json",
            *(evidence / f"formal/return_release_{task}/PASS" for task in ("prove", "cover")),
        ],
        locate=locate,
    )


def verify(build, layout, evidence, penzai, *, replay=False):
    signoff = read(layout / "signoff/signoff-report.json")
    locate = Path
    host_base = penzai
    if replay:
        # The archived build keeps its path relative to the silicon repository.
        # Resolve the Vivado manifest in its original directory structure first.
        odb = Path(signoff["odb"])
        local = (layout.resolve() / "chip_top.odb").relative_to(ROOT)
        require(
            odb.is_absolute() and odb.parts[-len(local.parts):] == local.parts,
            "Recorded layout does not match the selected build",
        )
        original = odb.parents[len(local.parts) - 1]
        locate = partial(replay_path, original=original, penzai=penzai)
        host_base = original.parent / "penzai"
    check = partial(check_inputs, locate=locate)
    views = {
        k: sha(layout / f"chip_top.{ext}")
        for k, ext in (
            ("odb", "odb"),
            ("def", "def"),
            ("nl", "nl.v"),
            ("pnl", "pnl.v"),
            ("sdc", "sdc"),
        )
    }
    gds = sha(build / "backend-final/final/gds/chip_top.gds")
    rtl = read(build / "rtl-sha256.json")
    require(
        set(rtl) == set(read(FLOW / "sources.json").values()), "Changed source list"
    )
    require(all(sha(ROOT / p) == h for p, h in rtl.items()), "Stale RTL")
    physical = read(evidence / "physical/backend.json")
    require(
        physical["candidate"] == views and physical["sha256"] == gds,
        "Backend views mismatch",
    )
    require(
        len(physical["metrics"]) == 13 and not any(physical["metrics"].values()),
        "Backend failed",
    )
    direct = read(evidence / "physical/extraction.json")
    require(
        direct["hashes"] == {"gds": gds, "def": views["def"], "pnl": views["pnl"]},
        "GDS extraction mismatch",
    )
    require(
        not any(direct["normalized_metrics"].values())
        and direct["power_pin_checks"] > 0,
        "GDS check failed",
    )
    eq = read(evidence / "gates/equivalence/summary.json")
    # A selected ECO can be staged without copying the full place-and-route run.
    # Check every available synthesis, including the independent RTL rebuild.
    syntheses = [
        p for p in (
            build / "route/06-yosys-synthesis/chip_top.nl.v",
            build / "qualification/from-rtl/synth/06-yosys-synthesis/chip_top.nl.v",
        ) if p.is_file()
    ]
    stagger = {"32": 4, "36": 4, "37": 4, "38": 4}
    require(
        eq["status"] == "PASS"
        and eq["return_stagger"] == {"synth": stagger, "route": stagger}
        and syntheses
        and all(eq["sha256"]["synth"] == sha(p) for p in syntheses)
        and eq["rtl_sha256"] == rtl
        and eq["sram_macros"] == 16
        and eq["sha256"]["powered"] == views["pnl"]
        and eq["sha256"]["route"] == views["nl"],
        "Equivalence evidence does not match the selected netlists",
    )
    for name, tests in (
        ("fp32-rev3-gate-chip", 2),
        ("fp32-rev3-gate-array2", 1),
        ("rev3-bridge", 1),
        ("random/gate", 1),
        ("bridge", 12),
    ):
        run = read(evidence / "gates" / name / "run.json")
        if name in ("bridge", "rev3-bridge"):
            check(run["bridge_sha256"])
        require(
            run["status"] == "PASS"
            and run["netlist_sha256"] == views["pnl"]
            and run["tests_passed"] == tests,
            f"Gate test failed or stale: {name}",
        )
    worst = margins(signoff)
    phase = read(layout / "phase-gates/phase-gates.json")
    require(
        len(phase["corners"]) == 9
        and {r["corner"] for r in phase["corners"]} == CORNERS,
        "Incomplete clock-gate matrix",
    )
    timing = [
        layout / "chip_top.odb",
        layout / "chip_top.sdc",
        *(layout / "signoff/spef" / f"{rc}.spef" for rc in ("min", "nom", "max")),
    ]
    check(signoff["inputs"], [*timing, layout / "chip_top.def"])
    require(
        len(phase["inputs"]) > len(timing)
        and phase["inputs"]
        == {k: v for k, v in signoff["inputs"].items() if k != signoff["def"]},
        "STA and clock-gate models or parasitics differ",
    )
    for tag in ("odb", "def"):
        require(sha(locate(signoff[tag])) == views[tag], "Unrelated STA input")
    fanout = read(layout / "fanout/fanout.json")
    pads = read(layout / "pad-load/pad-load.json")
    require(
        pads["odb_sha256"] == fanout["odb_sha256"] == views["odb"],
        "Electrical report mismatch",
    )
    host = read(evidence / "link/bridge-review.json")
    channel = read(evidence / "link/polling.json")
    return_review(channel, evidence, locate=locate)
    link = evidence / "link"
    reset = evidence / "reset"
    db = layout / "chip_top.odb"
    gds_file = build / "backend-final/final/gds/chip_top.gds"
    inputs = read(link / "inputs.json")
    # A fresh board extraction replaces the live geometry. A saved replay can
    # use its own copy, still checked against the original manifest digest.
    snapshot = link / "native.json"
    if replay and snapshot.is_file():
        recorded = str(original / "build/boards/geometry/native.json")
        require(recorded in inputs, "Missing recorded board geometry")
        inputs[snapshot] = inputs.pop(recorded)
    check(inputs, [db, gds_file])
    check(
        channel["inputs"],
        [
            link / "bridge-review.json",
            link / "bridge-adjusted-paths.json",
            link / "bridge-steady-paths.json",
        ],
    )
    host["route"] = locate(host["route"])
    check_host_route(host)
    sources = Path(host["route"]) / "source_files.tsv"
    require(
        sha(sources) == host["export"]["manifest"]["source_sha256"],
        "Stale FPGA manifest",
    )
    with sources.open() as f:
        files = {
            host_base / "fpga/build" / r["path"]: r["sha256"]
            for r in csv.DictReader(f, delimiter="\t")
        }
    require(len(files) == host["export"]["checked_sources"], "Incomplete FPGA sources")
    check(files)
    stop = read(evidence / "gates/reset/stop/stop.json")
    check(stop["inputs"])
    require(
        read(evidence / "pad/flat-results.json")["gds_sha256"] == gds,
        "Stale pad extraction",
    )
    routed = read(reset / "summary.json")
    release = read(reset / "as-routed/reset.json")
    assertion = read(reset / "as-routed/controlled-assertion.json")
    check(routed["inputs"], [db, gds_file])
    check(
        release["inputs"], [db, reset / "summary.json", link / "bridge-review.json"]
    )
    check(
        assertion["inputs"],
        [reset / "as-routed/reset.json", evidence / "gates/reset/stop/stop.json"],
    )
    require(
        routed["as_routed"]
        and len(release["cases"]) == 18
        and len(assertion["rows"]) == 36,
        "Incomplete reset screen",
    )
    reset_ns = {k: v[k] for k, v in assertion["worst"].items()}
    require(
        set(reset_ns)
        == {"last_hold_ns", "next_setup_ns", "release_setup_ns", "release_hold_ns"},
        "Missing reset boundary",
    )
    require(
        host["irq_mode"] == "polling_guard" and channel["passed"],
        "Board link review failed",
    )
    require(
        channel["study_sha256"]
        == sha(ROOT / "verification/boards/legacy/link/polling-300mm.json"),
        "Stale cable replay",
    )
    checks = {
        "pad_controls": len(pads["corners"]) == 9
        and all(
            len(c["cases"]["board"]) == 11
            and all(
                p["tied_controls"] == {"IE": "0", "OE": "1", "SL": "0"}
                for p in c["cases"]["board"].values()
            )
            for c in pads["corners"]
        ),
        "clock_stop": stop["irq_mode"] == "polling_guard"
        and stop["restarts"] == 12
        and stop["ignored_settling_samples"] == 52
        and stop["expected_high_ps"] == 23000
        and all(stop["high_ps_by_ctrl"][k] == [23000] * 4 for k in ("0", "1", "3")),
        "reset_channel": routed["status"] == "PASS",
        "controlled_reset": all(v >= 0 for v in reset_ns.values())
        and all(
            v >= 0
            for k, v in release["worst"].items()
            if k.startswith(("chain_", "release_", "routed_"))
        ),
        "host_clock": all(row["margin_ns"] >= 0 for row in host["phase"].values()),
        "timing": signoff["all_timing_pass"] and min(worst.values()) >= 0,
        "native": signoff["native"]
        == {"drc_markers": 0, "antenna_nets": 0, "antenna_pins": 0},
        "internal": signoff["internal_electrical_pass"],
        "clock_gates": phase["passed"],
        "fanout": signoff["project_fanout_pass"]
        and fanout["summary"]["project_fanout_pass"],
        "pad_slew": signoff["pad_output_transition_pass"] and pads["all_pass"],
        "strict": signoff["all_signoff_pass"],
    }
    source_files = [
        "runtime/core/packing.cpp",
        "runtime/drivers/asic_kr260.cpp",
        "fpga/bridge/kr260_asic_bridge_top.v",
        "fpga/bridge/axi_asic_bridge.sv",
    ]
    return {
        "scope": "Engineering checks only. Review power, package limits, controlled reset, precheck and the assigned shuttle ID separately.",
        "views": views,
        "gds": gds,
        "rtl": rtl,
        "penzai": {p: sha(penzai / p) for p in source_files},
        "host": host["route_sha256"],
        "timing": worst,
        "return_stagger": eq["return_stagger"],
        "raw_all_paths_passed": channel["raw_all_paths_passed"],
        "controlled_release": channel["controlled_release"],
        "link_ns": channel["ns"],
        "reset_ns": reset_ns,
        "checks": checks,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "layout", "evidence", "penzai"):
        ap.add_argument("--" + name, type=Path, required=True)
    ap.add_argument(
        "--replay",
        action="store_true",
        help="Recheck moved evidence against the saved report without writing files",
    )
    args = ap.parse_args()
    out = args.evidence / "candidate.json"
    if not args.replay:
        out.unlink(missing_ok=True)
    report = verify(args.build, args.layout, args.evidence, args.penzai, replay=args.replay)
    if args.replay:
        require(report == read(out), "Replay differs from the saved engineering report")
        print("Reproduced the saved engineering report")
    else:
        out.write_text(json.dumps(report, indent=2) + "\n")
    failed = [k for k, v in report["checks"].items() if v is not True]
    print("Engineering report", out)
    if failed:
        raise SystemExit("Open checks: " + ", ".join(failed))


if __name__ == "__main__":
    main()
