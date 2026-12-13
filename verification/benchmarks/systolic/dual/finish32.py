"""Route a 32-lane experiment from LibreLane's final global-route checkpoint.

Use the same floorplan, constraints and repair margins as the streamed layout.
Size clock branches from estimated global routes before the first detailed route.
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from route32 import PROFILE

# isort: split
# route32 adds the physical profile directory to sys.path.
from eco_final import (
    CLK_UPSIZE_TCL,
    PAD_FIX_TCL,
    STRIP_DIODES_TCL,
    corner_libs,
    run_step,
)

LAYERS = """set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5"""

FREEZE = """set_dont_touch [get_nets -of_objects [get_pins -filter "is_clock == true"]]
set clk_insts [get_cells -quiet {*clkbuf* *clk_root_buf*}]
if {[llength $clk_insts] > 0} { set_dont_touch $clk_insts }
set clk_nets [get_nets -quiet {*clk_PAD* *clk_root_buf*}]
if {[llength $clk_nets] > 0} { set_dont_touch $clk_nets }"""

LEGALIZE = """unset_dont_touch [get_nets -of_objects [get_pins -filter "is_clock == true"]]
if {[llength $clk_insts] > 0} { unset_dont_touch $clk_insts }
if {[llength $clk_nets] > 0} { unset_dont_touch $clk_nets }
detailed_placement
check_placement -verbose
global_connect"""

DETAIL = """detailed_route -droute_end_iter 64 -or_seed 42 -verbose 1 -drc_report_iter_step 5 -output_drc drt.drc
if {![design_is_routed -verbose]} {error "Incomplete route"}
check_antennas -report_file antenna.rpt
report_check_types -max_fanout -violators -no_line_splits > fanout.rpt
filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_16 gf180mcu_as_sc_mcu7t3v3__fillcap_8 gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v"""


def start(cfg, odb, pvt="ss_125C_3v00"):
    return [f"read_liberty {{{q}}}" for q in corner_libs(cfg, pvt)] + [
        f"read_db {{{odb}}}",
        "read_sdc chip_top.sdc",
        "set_propagated_clock [all_clocks]",
        LAYERS,
    ]


def route(build, work, begin):
    (state,) = (build / "route").glob("*-openroad-globalrouting-1/state_out.json")
    view = json.loads(state.read_text())
    cfg = json.loads((build / "resolved-config.json").read_text())
    skip = cfg.get("EXTRA_EXCLUDED_CELLS") or []
    work.mkdir(parents=True, exist_ok=begin != "size")
    shutil.copy2(view["sdc"], work / "chip_top.sdc")

    def step(name, cmds):
        if ["size", "hold", "global", "detail"].index(name) < begin_idx:
            return
        if shutil.disk_usage(work).free < 40 * 1024**3:
            raise OSError("Less than 40 GiB free")
        print(name, flush=True)
        run_step(work, name, cmds, 6)

    begin_idx = ["size", "hold", "global", "detail"].index(begin)
    step(
        "size",
        start(cfg, view["odb"])
        + [
            """if {![grt::have_routes]} {error "Missing global routes"}
estimate_parasitics -global_routing""",
            CLK_UPSIZE_TCL,
            STRIP_DIODES_TCL,
            PAD_FIX_TCL,
            (PROFILE / "implementation/return_stagger.tcl").read_text(),
            "detailed_placement",
            "check_placement -verbose",
            "set_dont_use {"
            + " ".join(skip + ["gf180mcu_as_sc_mcu7t3v3__buff_2"])
            + "}",
            FREEZE,
            """foreach inst [$block getInsts] {
    set nm [$inst getName]
    if {[string match *clkbuf* $nm] || [string match *clk_root_buf* $nm]} { $inst setPlacementStatus FIRM }
}
estimate_parasitics -placement
repair_design -max_wire_length 725 -slew_margin 43 -cap_margin 43 -verbose""",
            LEGALIZE,
            "write_db sized.odb",
        ],
    )
    step(
        "hold",
        start(cfg, "sized.odb", "ff_n40C_3v60")
        + [
            "estimate_parasitics -placement",
            "set_dont_use {" + " ".join(skip) + "}",
            FREEZE,
            "report_worst_slack -min",
            "repair_timing -hold -hold_margin 0.12 -verbose",
            "report_worst_slack -min",
            LEGALIZE,
            """set block [ord::get_db_block]
foreach net [$block getNets] {
    if {[$net getSigType] eq "POWER" || [$net getSigType] eq "GROUND"} {continue}
    set w [$net getWire]
    if {$w ne "NULL"} {odb::dbWire_destroy $w}
}
write_db prepared.odb""",
        ],
    )
    step(
        "global",
        start(cfg, "prepared.odb")
        + [
            """global_route -congestion_iterations 90 -verbose
repair_antennas gf180mcu_as_sc_mcu7t3v3__diode_2 -iterations 10 -ratio_margin 25
detailed_placement
check_placement -verbose
global_connect
global_route -congestion_iterations 90
write_db grt.odb
write_verilog -include_pwr_gnd grt.pnl.v
write_def grt.def"""
        ],
    )
    step("detail", start(cfg, "grt.odb") + [DETAIL])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", required=True, type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument(
        "--begin", choices=["size", "hold", "global", "detail"], default="size"
    )
    a = p.parse_args()
    if "26Q4" not in subprocess.check_output(["openroad", "-version"], text=True):
        p.error("Expected OpenROAD 26Q4")
    b = a.build.resolve()
    route(b, (a.out or b / "first").resolve(), a.begin)


if __name__ == "__main__":
    main()
