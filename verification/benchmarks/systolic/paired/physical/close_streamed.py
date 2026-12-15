"""Repair the streamed full-chip checkpoint under the original 25 MHz constraints.

Run from the project root. Every intermediate gets its own directory.
These engineering views support timing and power analysis.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from prepare_streamed import SEED_DEF, digest

PROFILE = Path("hardware/targets/gf180-asic/profile2-fp32").resolve()
HERE = Path(__file__).resolve().parent
FINAL_DEF = "de76ed793f19bc3dbc64a23788a521814b1a256a26a4d735a394e7976ec65f0a"
STAGES = [
    (3, "0d39ddb1a05ecc2860046626459ba883a9a61970e97e59b37e8d562c37105c73"),
    (4, "28e498ca1a739b27742ba1018031800005cee6affb1cae77dce8273736b5332b"),
]


def review(build, layout, pair=False, snapshot=False, banked=False):
    failed = []
    for name in (
        "signoff",
        "phase_gate_review",
        "host_link_review",
        "fanout_review",
        "pad_load_review",
    ):
        args = ["--build", build]
        if name == "signoff":
            args += [
                "--out",
                layout / "signoff",
                "--threads",
                "6",
                "--sdc",
                layout / "chip_top.sdc",
                "--odb",
                layout / "chip_top.odb",
                "--def-file",
                layout / "chip_top.def",
            ]
        else:
            args += ["--layout", layout]
        if name == "phase_gate_review" and (pair or snapshot or banked):
            args += ["--banked" if banked else "--snapshot" if snapshot else "--pair"]
        if name == "pad_load_review":
            args += ["--require-clean"]
        with (layout / f"{name}.log").open("w") as log:
            proc = subprocess.run(
                [sys.executable, PROFILE / f"{name}.py", *args],
                check=False,
                cwd=layout,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print(f"{name} returned {proc.returncode}. See {log.name}", flush=True)
        if proc.returncode:
            failed.append(name)
    if failed:
        raise SystemExit(f"Open review items in {', '.join(failed)}")


def repair(build, out):
    from eco_final import (
        CLK_UPSIZE_TCL,
        PAD_FIX_TCL,
        STRIP_DIODES_TCL,
        corner_libs,
        run_step,
    )

    seed = build / "localroute"
    if digest(seed / "chip_top.def") != SEED_DEF:
        raise ValueError("Recompute the site-specific repairs on a different layout")
    cfg = json.loads((build / "resolved-config.json").read_text())
    work = out / "reroute"
    work.mkdir(parents=True)
    layer = """set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5"""

    def libs(p):
        return [f"read_liberty {{{q}}}" for q in corner_libs(cfg, p)]

    def start(odb, p="ss_125C_3v00", spef=None):
        s = libs(p) + [f"read_db {{{odb}}}"]
        if spef:
            s += [
                "remove_fillers",
                """clear_global_connect
add_global_connection -net VDD -pin_pattern {^(VDD|VNW)$} -power
add_global_connection -net VSS -pin_pattern {^(VSS|VPW)$} -ground
global_connect""",
                f"read_spef {{{spef}}}",
            ]
        return s + ["read_sdc chip_top.sdc", "set_propagated_clock [all_clocks]", layer]

    skip = cfg.get("EXTRA_EXCLUDED_CELLS") or []
    lock = """set_dont_touch [get_nets -of_objects [get_pins -filter "is_clock == true"]]
set clk_insts [get_cells -quiet {*clkbuf* *clk_root_buf*}]
if {[llength $clk_insts] > 0} { set_dont_touch $clk_insts }
set clk_nets [get_nets -quiet {*clk_PAD* *clk_root_buf*}]
if {[llength $clk_nets] > 0} { set_dont_touch $clk_nets }"""
    unlock = """unset_dont_touch [get_nets -of_objects [get_pins -filter "is_clock == true"]]
if {[llength $clk_insts] > 0} { unset_dont_touch $clk_insts }
if {[llength $clk_nets] > 0} { unset_dont_touch $clk_nets }
detailed_placement
check_placement -verbose
global_connect"""

    def execute(name, t, threads=6):
        print(name, flush=True)
        run_step(work, name, t, threads)

    def buffer_and_repair_hold():
        shutil.copy2(seed / "chip_top.sdc", work / "chip_top.sdc")
        execute(
            "size",
            start(seed / "chip_top.odb", spef=seed / "signoff/spef/max.spef")
            + [
                CLK_UPSIZE_TCL,
                STRIP_DIODES_TCL,
                PAD_FIX_TCL,
                (PROFILE / "implementation/return_stagger.tcl").read_text(),
                "detailed_placement",
                "check_placement -verbose",
                "set_dont_use {"
                + " ".join(skip + ["gf180mcu_as_sc_mcu7t3v3__buff_2"])
                + "}",
                lock,
                """foreach inst [$block getInsts] {
set nm [$inst getName]
if {[string match *clkbuf* $nm] || [string match *clk_root_buf* $nm]} { $inst setPlacementStatus FIRM }
}
estimate_parasitics -placement
repair_design -max_wire_length 725 -slew_margin 43 -cap_margin 43 -verbose""",
                unlock,
                "write_db sized.odb",
            ],
        )
        execute(
            "hold",
            start("sized.odb", "ff_n40C_3v60")
            + [
                "estimate_parasitics -placement",
                "set_dont_use {" + " ".join(skip) + "}",
                lock,
                "report_worst_slack -min",
                "repair_timing -hold -hold_margin 0.12 -verbose",
                "report_worst_slack -min",
                unlock,
                """set block [ord::get_db_block]
foreach net [$block getNets] {
    if {[$net getSigType] eq "POWER" || [$net getSigType] eq "GROUND"} { continue }
    set w [$net getWire]
    if {$w ne "NULL"} { odb::dbWire_destroy $w }
}
write_db prepared.odb""",
            ],
        )

    def global_route():
        execute(
            "global",
            start("prepared.odb")
            + [
                """global_route -congestion_iterations 90 -verbose
repair_antennas gf180mcu_as_sc_mcu7t3v3__diode_2 -iterations 10 -ratio_margin 25
detailed_placement
check_placement -verbose
global_connect
global_route -congestion_iterations 90
write_db grt.odb"""
            ],
        )

    def finish(step):
        checkpoint = "write_db routed.odb" if step == 5 else ""
        return (
            f"detailed_route -droute_end_iter 64 -or_seed 42 -verbose 1 -drc_report_iter_step {step} -output_drc drt.drc\n"
            + """if {![design_is_routed -verbose]} {error "incomplete route"}
"""
            + checkpoint
            + """
check_antennas -report_file antenna.rpt
report_check_types -max_fanout -violators -no_line_splits > fanout.rpt
filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_16 gf180mcu_as_sc_mcu7t3v3__fillcap_8 gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v"""
        )

    buffer_and_repair_hold()
    global_route()
    execute("route", start("grt.odb") + [finish(5)], 10)

    for stage, expected in STAGES:
        if digest(work / "chip_top.def") != expected:
            raise ValueError(
                f"Different route before stage {stage}. Recompute defects and legal sites."
            )
        prev = work
        work = out / f"step-{stage}"
        work.mkdir()
        shutil.copy2(prev / "chip_top.sdc", work / "chip_top.sdc")
        execute(
            "local",
            start(prev / "chip_top.odb")
            + [
                (HERE / "local.tcl").read_text(),
                (HERE / f"sites-{stage}.tcl").read_text(),
                """global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose""",
                finish(4) + "\n",
            ],
            6,
        )
    return work


def configure(tool_path):
    sys.path.insert(0, str(PROFILE))
    if tool_path:
        tool = tool_path.resolve(strict=True)
        if tool.name != "openroad":
            raise ValueError("The OpenROAD binary must be named openroad")
        os.environ["PATH"] = str(tool.parent) + os.pathsep + os.environ["PATH"]
    version = subprocess.check_output(["openroad", "-version"], text=True)
    if "26Q4" not in version:
        raise ValueError(f"Expected OpenROAD 26Q4, found {version.strip()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build",
        type=Path,
        required=True,
        help="Streamed build containing localroute/",
    )
    parser.add_argument("--out", type=Path, help="Scratch directory for a reroute")
    parser.add_argument(
        "--review-only", type=Path, help="Run the route reviews on an existing layout"
    )
    parser.add_argument("--openroad-tcl", type=Path, help="OpenROAD 26Q4 binary")
    args = parser.parse_args()
    build = args.build.resolve(strict=True)
    if bool(args.out) == bool(args.review_only):
        parser.error("Provide exactly one of --out or --review-only")
    if not PROFILE.is_dir():
        parser.error("Run from the repository root")
    if args.out and shutil.disk_usage(build).free < 40 * 1024**3:
        parser.error("Restore at least 40 GiB of free space before routing")
    configure(args.openroad_tcl)
    layout = (
        args.review_only.resolve(strict=True)
        if args.review_only
        else repair(build, args.out.resolve())
    )
    if digest(layout / "chip_top.def") != FINAL_DEF:
        parser.error("Different final DEF. Review the new route independently.")
    review(build, layout)


if __name__ == "__main__":
    main()
