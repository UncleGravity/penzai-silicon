"""Replay the diode and buffer ECO on the saved Profile-2 warm-reset route.

The cell names and placement sites are specific to this one layout. Never
apply them to a fresh implementation. Write a new directory and run the full
signoff flow on it before using any of the new views.
"""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from signoff import ROOT, corner_libs, run_openroad

SOURCE = ROOT / "build/asic/profile2-warm-reset"
ODB = "913e38df7267593f906b3af8bb0ca0982a3d46a781fb759fac6079e86c74458c"
SDC = "ed9007d0b594eda4aa8eaadd8d04b9b6fcdbc38d7e8ff73c89d217f2b9e47e3a"

# This list is in ECO order. Retain the protection on three long branches
# and split their loads instead. Verify the result again after routing.
REPAIR = r"""
set_propagated_clock [all_clocks]
set sta_report_default_digits 7
set block [ord::get_db_block]
remove_fillers
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5
global_route -start_incremental
foreach id {
    424 21 396 158 287 598 228 599 600 713 735 536 531 538 202 288 303 307 204
    533 556 534 559 560 561 565 569 574 575 577 578 215 542 239 248 249 250 543 642 643
} {
    set inst [$block findInst ANTENNA_$id]
    if {[[$inst getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Wrong cell $id"}
    odb::dbInst_destroy $inst
}
proc split_loads {id x y endpoints} {
    global block
    set net [$block findNet net$id]
    set stem eco_branch_$id
    set buf [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_2] ${stem}_buf]
    set n [odb::dbNet_create $block $stem]
    $buf setLocation $x $y
    $buf setPlacementStatus PLACED
    [$buf findITerm A] connect $net
    [$buf findITerm Y] connect $n
    foreach endpoint $endpoints {
        lassign [split $endpoint /] i p
        set term [[$block findInst $i] findITerm $p]
        if {[$term getNet] ne $net} {error "Wrong load $endpoint"}
        $term disconnect
        $term connect $n
    }
    puts "Split $id into [llength [$net getITerms]] and [llength [$n getITerms]] terminals"
}
split_loads 1764 1657600 1215200 {_43136_/C _43061_/B fanout1763/A ANTENNA_701/DIODE}
split_loads 3053 2932000 2602800 {_34607_/A _34386_/A ANTENNA_591/DIODE ANTENNA_590/DIODE}

split_loads 1776 1820000 1074080 {fanout1775/A fanout1774/A ANTENNA_702/DIODE ANTENNA_703/DIODE ANTENNA_734/DIODE}
# Protect the remote read-data input on the same net.
set diode [$block findInst ANTENNA_309]
$diode setLocation 3680320 1536640
# Reuse a same-parent balancing buffer for the distant falling-edge register.
set leaf [$block findInst clkload11]
set out [$leaf findITerm Y]
if {[$out getNet] ne "NULL" || [[[$leaf findITerm A] getNet] getName] ne "clknet_5_23__leaf_clk_PAD2CORE_regs"} {error "Not a spare sibling"}
$leaf setLocation 6222720 1301440
set ck [[$block findInst _49110_] findITerm CLK]
if {[[[$block findInst clkbuf_leaf_146_clk_PAD2CORE_regs] findITerm A] getNet] ne [[$leaf findITerm A] getNet] || [[$ck getNet] getName] ne "clknet_leaf_146_clk_PAD2CORE_regs"} {error "Wrong clock"}
set sub [odb::dbNet_create $block clknet_reg_spare_11]
$sub setSigType CLOCK
$out connect $sub
$ck disconnect
$ck connect $sub
detailed_placement

global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose
detailed_route -droute_end_iter 64 -or_seed 42 -drc_report_iter_step 4 -verbose 1 -output_drc drt.drc
if {![design_is_routed -verbose]} {error "Unrouted nets"}
set ant [check_antennas -report_file antenna.rpt]
puts "ANTENNA CHECK $ant"
report_check_types -max_fanout -violators -no_line_splits > raw.rpt
if {$ant || [file size drt.drc] || [file size raw.rpt]} {error "Route, antenna or fanout check failed"}
filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_16 gf180mcu_as_sc_mcu7t3v3__fillcap_8 gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v
"""


def script(build):
    layout = build / "candidate"
    odb, sdc = (layout / name for name in ("chip_top.odb", "chip_top.sdc"))
    for path, expected in ((odb, ODB), (sdc, SDC)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Fanout ECO requires the original warm-reset input at {path}")
    cfg = json.loads((build / "resolved-config.json").read_text())
    lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "ff_n40C_3v60")]
    lines.extend([f"read_db {{{odb}}}", f"read_sdc {{{sdc}}}", REPAIR])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, required=True, help="Fresh layout directory")
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    tcl = script(build)
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(build / "candidate/chip_top.sdc", out / "chip_top.sdc")
    run_openroad(out, "repair", tcl, threads=8)
    print(f"Run make signoff-profile2 PROFILE2_BUILD={build} PROFILE2_LAYOUT={out}")


if __name__ == "__main__":
    main()
