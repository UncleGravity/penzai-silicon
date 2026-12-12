#!/usr/bin/env python3
"""Iterative extracted-RC electrical + hold polish pass for Profile-2 Rev 3 ASIC.

Closes internal slew, capacitance, library fanout, hold, DRC, and antenna to 0
across all 9 PVT x RC corners using real extracted max.spef:
  - Enforces single-load local buffering on clk_pad/Y (clkbuff_8), rst_n_pad/Y,
    and input/bidir Y pad nets so pad outputs never violate Liberty max_fanout=1
    or collect long-wire antenna diodes.
  - Upsizes any clock buffer whose extracted max_ss slew exceeds 1.25 ns
    (clkbuff_4 -> clkbuff_8 -> clkbuff_12).
  - Iterates extracted-RC repair_design (-slew_margin 30 -cap_margin 30, buff_4+)
    + ff_n40C_3v60 hold polish + 16T route/antenna convergence + OpenRCX max.spef
    re-extraction until 0 internal slew, 0 cap, and 0 library fanout violations.
  - Runs full 3-RC extraction + 9-corner parallel STA via signoff.py.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from implement import DEFAULT_BUILD

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def corner_libs(cfg: dict, pvt: str) -> list[str]:
    key = f"*_{pvt}"
    libs = [*cfg["CELL_LIBS"][key], *cfg["PAD_LIBS"][key]]
    for m in cfg["MACROS"].values():
        for lk, lv in m.get("lib", {}).items():
            if lk in ("*", key):
                libs.extend(lv)
    return libs


def run_step(work: Path, name: str, lines: list[str], threads: int) -> str:
    tcl = work / f"{name}.tcl"
    log = work / f"{name}.log"
    tcl.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with log.open("w", encoding="utf-8") as fh:
        r = subprocess.run(
            ["openroad", "-threads", str(threads), "-no_init", "-exit", str(tcl)],
            cwd=work,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
    text = log.read_text(encoding="utf-8", errors="replace")
    if r.returncode != 0:
        tail = "\n".join(text.splitlines()[-30:])
        raise RuntimeError(f"{name} failed (rc={r.returncode}). See {log}\n{tail}")
    return text


PAD_FIX_TCL = r"""
# Ensure clk_pad/Y, rst_n_pad/Y, and input/bidir Y pad receivers each drive a single local buffer
# placed right inside CORE_AREA adjacent to the pad (fanout == 1, short net, zero diodes on pad net).
proc buffer_pad_net {block pad_inst_name buf_master_name tag} {
    set pad [$block findInst $pad_inst_name]
    if {$pad eq "NULL"} { return 0 }
    set y_it [$pad findITerm Y]
    if {$y_it eq "NULL"} { return 0 }
    set net [$y_it getNet]
    if {$net eq "NULL"} { return 0 }

    set sinks {}
    set non_diode_sinks {}
    foreach it [$net getITerms] {
        if {$it eq $y_it} { continue }
        lappend sinks $it
        set mname [[[$it getInst] getMaster] getName]
        if {![string match "*diode*" $mname]} {
            lappend non_diode_sinks $it
        }
    }
    if {[llength $sinks] == 0} { return 0 }

    # Skip if the pad already drives a single dedicated local pad buffer
    if {[llength $sinks] == 1} {
        set s0_name [[[lindex $sinks 0] getInst] getName]
        if {[string match "*_buf_inst*" $s0_name]} { return 0 }
    }

    # Compute distance from pad Y pin to its single sink (if only 1 sink total)
    set pad_bbox [$pad getBBox]
    set px [expr {([$pad_bbox xMin] + [$pad_bbox xMax]) / 2}]
    set py [expr {([$pad_bbox yMin] + [$pad_bbox yMax]) / 2}]
    set need_buf [expr {[llength $sinks] > 1}]
    if {!$need_buf && [llength $sinks] == 1} {
        set s0 [lindex $sinks 0]
        set sb [[$s0 getInst] getBBox]
        set sx [expr {([$sb xMin] + [$sb xMax]) / 2}]
        set sy [expr {([$sb yMin] + [$sb yMax]) / 2}]
        set dbu [$block getDbUnitsPerMicron]
        set dist_um [expr {(abs($px - $sx) + abs($py - $sy)) / double($dbu)}]
        if {$dist_um > 250.0} { set need_buf 1 }
    }
    if {!$need_buf} { return 0 }

    set db [ord::get_db]
    set master [$db findMaster $buf_master_name]
    if {$master eq "NULL"} { error "Missing master $buf_master_name" }

    # Disconnect any antenna diodes on the old pad net so they don't keep fanout > 1
    set rem_sinks {}
    foreach it $sinks {
        set inst [$it getInst]
        set mname [[$inst getMaster] getName]
        if {[string match "*diode*" $mname]} {
            $it disconnect
            odb::dbInst_destroy $inst
        } else {
            lappend rem_sinks $it
        }
    }
    if {[llength $rem_sinks] == 0} { return 0 }

    set new_net_name "${tag}_buf_net"
    set new_inst_name "${tag}_buf_inst"
    set idx 0
    while {[$block findInst $new_inst_name] ne "NULL" || [$block findNet $new_net_name] ne "NULL"} {
        incr idx
        set new_net_name "${tag}_buf_net_${idx}"
        set new_inst_name "${tag}_buf_inst_${idx}"
    }

    set new_net [odb::dbNet_create $block $new_net_name]
    $new_net setSigType [$net getSigType]
    set new_inst [odb::dbInst_create $block $master $new_inst_name]

    # Place near pad clamped inside core area
    set core [$block getCoreArea]
    set cx [expr {max([$core xMin] + 10000, min([$core xMax] - 10000, $px))}]
    set cy [expr {max([$core yMin] + 10000, min([$core yMax] - 10000, $py))}]
    $new_inst setLocation $cx $cy
    $new_inst setPlacementStatus PLACED

    foreach it $rem_sinks {
        $it disconnect
        $it connect $new_net
    }
    [$new_inst findITerm A] connect $net
    [$new_inst findITerm Y] connect $new_net
    puts "PAD-BUF: inserted $new_inst_name ($buf_master_name) on $pad_inst_name/Y (sinks=[llength $rem_sinks])"
    return 1
}

set block [ord::get_db_block]
buffer_pad_net $block "clk_pad" "gf180mcu_as_sc_mcu7t3v3__clkbuff_8" "clk_root"
buffer_pad_net $block "rst_n_pad" "gf180mcu_as_sc_mcu7t3v3__buff_8" "rst_n_root"
foreach inst [$block getInsts] {
    set mname [[$inst getMaster] getName]
    if {[string match "gf180mcu_ocd_io__in_*" $mname] || [string match "gf180mcu_ocd_io__bi_*" $mname]} {
        set iname [$inst getName]
        if {$iname ne "clk_pad" && $iname ne "rst_n_pad"} {
            regsub -all {[^A-Za-z0-9_]} $iname "_" safe
            buffer_pad_net $block $iname "gf180mcu_as_sc_mcu7t3v3__buff_8" "in_${safe}"
        }
    }
}
"""

STRIP_DIODES_TCL = r"""
# Remove all existing antenna diodes before buffering/resizing so repair_design
# never leaves orphan diodes stranded at the far end of split nets.
# stage2-route runs fresh repair_antennas on the newly routed nets.
set block [ord::get_db_block]
set diodes_removed 0
set to_del {}
foreach inst [$block getInsts] {
    set mname [[$inst getMaster] getName]
    if {[string match "*diode*" $mname]} {
        lappend to_del $inst
    }
}
foreach inst $to_del {
    foreach it [$inst getITerms] {
        $it disconnect
    }
    odb::dbInst_destroy $inst
    incr diodes_removed
}
puts "DIODE-STRIP: removed $diodes_removed stale antenna diodes"

# Prune any buffer/inverter whose output net became loadless after stripping diodes
set pruned 0
while {1} {
    set dead {}
    foreach inst [$block getInsts] {
        set mname [[$inst getMaster] getName]
        if {![string match "*__buff_*" $mname] && ![string match "*__dly*" $mname]} { continue }
        set yit [$inst findITerm Y]
        if {$yit eq "NULL"} { set yit [$inst findITerm Z] }
        if {$yit eq "NULL"} { continue }
        set ynet [$yit getNet]
        if {$ynet eq "NULL"} {
            lappend dead $inst
        } elseif {[llength [$ynet getITerms]] <= 1 && [llength [$ynet getBTerms]] == 0} {
            lappend dead $inst
        }
    }
    if {[llength $dead] == 0} { break }
    foreach inst $dead {
        set yit [$inst findITerm Y]
        if {$yit eq "NULL"} { set yit [$inst findITerm Z] }
        set ynet "NULL"
        if {$yit ne "NULL"} { set ynet [$yit getNet] }
        foreach it [$inst getITerms] { $it disconnect }
        odb::dbInst_destroy $inst
        if {$ynet ne "NULL" && [llength [$ynet getITerms]] == 0 && [llength [$ynet getBTerms]] == 0} {
            odb::dbNet_destroy $ynet
        }
        incr pruned
    }
}
puts "DIODE-STRIP: pruned $pruned loadless buffers"
"""

CLK_UPSIZE_TCL = r"""
# Upsize any clock buffer whose extracted max_ss output slew exceeds 1.25 ns
set block [ord::get_db_block]
set upsized 0
foreach cell [get_cells -quiet *clk*] {
    set cname [get_full_name $cell]
    set ref [get_property $cell ref_name]
    set ypin [get_pins -quiet "${cname}/Y"]
    if {[llength $ypin] == 0} { continue }
    set slw [get_property $ypin slew_max]
    if {$slw eq "" || $slw eq "INF"} { continue }
    # OpenSTA get_property slew_max is in library time units (ns)
    if {$slw < 1e-6} { set slw_ns [expr {$slw * 1e9}] } else { set slw_ns $slw }
    if {$slw_ns > 1.25} {
        set dbinst [$block findInst $cname]
        if {$ref eq "gf180mcu_as_sc_mcu7t3v3__clkbuff_4"} {
            if {$dbinst ne "NULL"} { $dbinst setPlacementStatus PLACED }
            replace_cell $cell gf180mcu_as_sc_mcu7t3v3__clkbuff_8
            puts "CLK-UPSIZE: $cname clkbuff_4 -> clkbuff_8 (slew=${slw_ns} ns)"
            incr upsized
        } elseif {$ref eq "gf180mcu_as_sc_mcu7t3v3__clkbuff_8"} {
            if {$dbinst ne "NULL"} { $dbinst setPlacementStatus PLACED }
            replace_cell $cell gf180mcu_as_sc_mcu7t3v3__clkbuff_12
            puts "CLK-UPSIZE: $cname clkbuff_8 -> clkbuff_12 (slew=${slw_ns} ns)"
            incr upsized
        }
    }
}
puts "CLK-UPSIZE total: $upsized"
"""


def quick_max_ss_check(odb: Path, def_path: Path, sdc: Path, cfg: dict, work: Path, threads: int) -> tuple[Path, dict]:
    """Extract max.spef and audit max_ss_125C_3v00 electrical violations."""
    sys.path.insert(0, str(HERE))
    import signoff as so

    spef_max = so.extract_rc(def_path, cfg, work / "spef", "max", min(threads, 8))
    res = so.run_sta_corner(odb, sdc, spef_max, cfg, work, "ss_125C_3v00", "max")
    return spef_max, res


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--src", type=Path, help="Input layout dir (default: auto-detect latest <build>/route STAPostPNR)")
    parser.add_argument("--out", type=Path, help="Output directory (default: <build>/eco-final)")
    parser.add_argument("--threads", type=int, default=16)
    parser.add_argument("--max-iters", type=int, default=3)
    args = parser.parse_args()

    build = args.build.resolve()
    out = (args.out or build / "eco-final").resolve()
    if (build / "candidate").exists() and not args.out:
        parser.error("A layout has been selected. Use a fresh --out to explore further repairs.")
    out.mkdir(parents=True, exist_ok=True)

    cfg = json.loads((build / "resolved-config.json").read_text())
    if args.src:
        src = args.src.resolve()
        odb_cur = (src / "chip_top.odb").resolve(strict=True)
        spef_max = (src / "signoff/spef/max.spef").resolve(strict=True)
        sdc_cur = (src / "chip_top.sdc").resolve(strict=True)
    else:
        sta_dir = sorted((build / "route").glob("*-openroad-stapostpnr"))[-1]
        rcx_dir = sorted((build / "route").glob("*-openroad-rcx"))[-1]
        state = json.loads((sta_dir / "state_out.json").read_text())
        odb_cur = Path(state["odb"]).resolve(strict=True)
        sdc_cur = Path(state["sdc"]).resolve(strict=True)
        spef_candidates = sorted(rcx_dir.glob("max/*.spef"))
        if not spef_candidates:
            spef_candidates = [Path(v) for k, v in (state.get("spef") or {}).items() if k.startswith("max")]
        spef_max = spef_candidates[0].resolve(strict=True)

    excl_base = list(cfg.get("EXTRA_EXCLUDED_CELLS") or [])
    excl_no_buff2 = " ".join([*excl_base, "gf180mcu_as_sc_mcu7t3v3__buff_2"])
    excl_str = " ".join(excl_base)
    stagger = "ASIC_RETURN_STAGGER" in cfg["VERILOG_DEFINES"]
    return_placement = (HERE / "implementation/return_stagger.tcl").read_text() if stagger else ""
    fill_cells = " ".join([
        "gf180mcu_as_sc_mcu7t3v3__fillcap_16",
        "gf180mcu_as_sc_mcu7t3v3__fillcap_8",
        "gf180mcu_as_sc_mcu7t3v3__fillcap_4",
        "gf180mcu_as_sc_mcu7t3v3__fill_2",
        "gf180mcu_as_sc_mcu7t3v3__fill_1",
    ])

    t_all = time.perf_counter()
    for it in range(1, args.max_iters + 1):
        t0 = time.perf_counter()
        slew_margin = 35 + 7 * (it - 1)  # 35%, 42%, 49%
        cap_margin = 35 + 7 * (it - 1)
        max_wl = max(550, 900 - 175 * (it - 1))  # 900, 725, 550 um
        print(f"\n=== ECO Pass {it}/{args.max_iters} (slew_margin={slew_margin}%, cap_margin={cap_margin}%, max_wl={max_wl}um) ===", flush=True)

        odb_1a = out / f"iter{it}-stage1a-slew.odb"
        lines_1a = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "ss_125C_3v00")] + [
            f"read_db {{{odb_cur}}}",
            "remove_fillers",
            f"read_spef {{{spef_max}}}",
            f"read_sdc {{{sdc_cur}}}",
            "set_propagated_clock [all_clocks]",
            "set_wire_rc -signal -layers {Metal2 Metal3 Metal4}",
            "set_wire_rc -clock -layers {Metal4 Metal5}",
            "set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5",
            # 1) Upsize any clock buffer exceeding 1.25 ns under real extracted max.spef
            CLK_UPSIZE_TCL,
            # 2) Strip all stale antenna diodes before buffering/resizing (re-inserted cleanly in stage2)
            STRIP_DIODES_TCL,
            # 3) Ensure every input/bidir/clk/rst pad drives a single local buffer (lib_fanout == 0)
            PAD_FIX_TCL,
            return_placement,
            "detailed_placement",
            "check_placement -verbose",
            f"set_dont_use {{{excl_no_buff2}}}",
            # Protect lean CTS clock tree (including newly inserted clk_root_buf_inst)
            "set_dont_touch [get_nets -of_objects [get_pins -filter \"is_clock == true\"]]",
            "set clk_insts [get_cells -quiet {*clkbuf* *clk_root_buf*}]",
            "if {[llength $clk_insts] > 0} { set_dont_touch $clk_insts }",
            "set clk_nets [get_nets -quiet {*clk_PAD* *clk_root_buf*}]",
            "if {[llength $clk_nets] > 0} { set_dont_touch $clk_nets }",
            "set block [ord::get_db_block]",
            "foreach inst [$block getInsts] {",
            "    set nm [$inst getName]",
            "    if {[string match *clkbuf* $nm] || [string match *clk_root_buf* $nm]} { $inst setPlacementStatus FIRM }",
            "}",
            # Re-estimate placement parasitics cleanly after diode strip and cap wire length <= max_wl
            "estimate_parasitics -placement",
            f"repair_design -max_wire_length {max_wl} -slew_margin {slew_margin} -cap_margin {cap_margin} -verbose",
            "unset_dont_touch [get_nets -of_objects [get_pins -filter \"is_clock == true\"]]",
            "if {[llength $clk_insts] > 0} { unset_dont_touch $clk_insts }",
            "if {[llength $clk_nets] > 0} { unset_dont_touch $clk_nets }",
            "detailed_placement",
            "check_placement -verbose",
            "global_connect",
            f"write_db {{{odb_1a}}}",
        ]
        log_1a = run_step(out, f"iter{it}-stage1a-slew", lines_1a, args.threads)
        for ln in log_1a.splitlines():
            if any(k in ln for k in ("RSZ-", "PAD-BUF:", "CLK-UPSIZE", "DIODE-STRIP:")):
                print(" ", ln, flush=True)

        odb_1b = out / f"iter{it}-stage1b-unrouted.odb"
        lines_1b = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "ff_n40C_3v60")] + [
            f"read_db {{{odb_1a}}}",
            f"read_sdc {{{sdc_cur}}}",
            "set_propagated_clock [all_clocks]",
            "set_wire_rc -signal -layers {Metal2 Metal3 Metal4}",
            "set_wire_rc -clock -layers {Metal4 Metal5}",
            "set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5",
            "estimate_parasitics -placement",
            f"set_dont_use {{{excl_str}}}",
            "set_dont_touch [get_nets -of_objects [get_pins -filter \"is_clock == true\"]]",
            "set clk_insts [get_cells -quiet {*clkbuf* *clk_root_buf*}]",
            "if {[llength $clk_insts] > 0} { set_dont_touch $clk_insts }",
            "set clk_nets [get_nets -quiet {*clk_PAD* *clk_root_buf*}]",
            "if {[llength $clk_nets] > 0} { set_dont_touch $clk_nets }",
            "puts \"=== HOLD BEFORE ===\"",
            "report_worst_slack -min",
            "repair_timing -hold -hold_margin 0.12 -verbose",
            "puts \"=== HOLD AFTER ===\"",
            "report_worst_slack -min",
            "unset_dont_touch [get_nets -of_objects [get_pins -filter \"is_clock == true\"]]",
            "if {[llength $clk_insts] > 0} { unset_dont_touch $clk_insts }",
            "if {[llength $clk_nets] > 0} { unset_dont_touch $clk_nets }",
            "detailed_placement",
            "check_placement -verbose",
            "global_connect",
            "set block [ord::get_db_block]",
            "set cleared 0",
            "foreach net [$block getNets] {",
            "    set st [$net getSigType]",
            "    if {$st eq \"POWER\" || $st eq \"GROUND\"} { continue }",
            "    set w [$net getWire]",
            "    if {$w ne \"NULL\"} { odb::dbWire_destroy $w; incr cleared }",
            "}",
            "puts \"Cleared regular wires on $cleared nets (PDN SWires untouched).\"",
            f"write_db {{{odb_1b}}}",
        ]
        log_1b = run_step(out, f"iter{it}-stage1b-hold", lines_1b, args.threads)
        for ln in log_1b.splitlines():
            if any(k in ln for k in ("RSZ-", "worst slack", "=== ", "Cleared regular")):
                print(" ", ln, flush=True)

        lines_2 = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "ss_125C_3v00")] + [
            f"read_db {{{odb_1b}}}",
            f"read_sdc {{{sdc_cur}}}",
            "set_wire_rc -signal -layers {Metal2 Metal3 Metal4}",
            "set_wire_rc -clock -layers {Metal4 Metal5}",
            "set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5",
            # The staggered layout needed 38 iterations with the upper-metal clock tree.
            "global_route -congestion_iterations 80 -verbose",
            "repair_antennas gf180mcu_as_sc_mcu7t3v3__diode_2 -iterations 10 -ratio_margin 25",
            "detailed_placement",
            "check_placement -verbose",
            "global_connect",
            "global_route -congestion_iterations 80",
            "for {set pass 0} {$pass < 5} {incr pass} {",
            "    puts \"=== DRT PASS $pass ===\"",
            "    detailed_route -droute_end_iter 64 -or_seed 42 -verbose 1 -drc_report_iter_step 5 -output_drc drt-pass-${pass}.drc",
            "    set ant [check_antennas -report_file antenna-pass-${pass}.rpt]",
            "    puts \"Pass $pass antenna return: $ant\"",
            # Never leave an unconnected diode after the last routing pass.
            # Let the final checks report any remaining antenna violations.
            "    if {$ant == 0 || $pass == 4} { break }",
            "    repair_antennas gf180mcu_as_sc_mcu7t3v3__diode_2 -ratio_margin 25",
            "    detailed_placement",
            "    global_connect",
            "}",
            f"filler_placement {{{fill_cells}}}",
            "global_connect",
            "check_placement -verbose",
            "foreach rail {VDD VSS DVDD DVSS} {",
            "    check_power_grid -net $rail -dont_require_terminals -error_file \"${rail}-pg.rpt\"",
            "}",
            f"write_db {{{out}/chip_top.odb}}",
            f"write_def {{{out}/chip_top.def}}",
            f"write_verilog -include_pwr_gnd {{{out}/chip_top.pnl.v}}",
            f"write_verilog {{{out}/chip_top.nl.v}}",
            f"write_sdc {{{out}/chip_top.sdc}}",
        ]
        run_step(out, f"iter{it}-stage2-route", lines_2, args.threads)

        odb_cur = out / "chip_top.odb"
        sdc_cur = out / "chip_top.sdc"
        spef_max, chk = quick_max_ss_check(odb_cur, out / "chip_top.def", sdc_cur, cfg, out / f"iter{it}-check", args.threads)
        v = chk["violations"]
        int_slew = v["slew_core"] + v["slew_sram"] + v["slew_clk"] + v["slew_pad_in"]
        print(
            f"  Pass {it} max_ss check ({time.perf_counter()-t0:.1f}s): "
            f"setup={chk['setup_slack_ns']:+.3f} ns  int_slew={int_slew} (lib={v['lib_slew_internal']}, worst={chk['worst_internal_slew_ns']} ns)  "
            f"cap={v['cap']}  lib_fo={v['lib_fanout']}",
            flush=True,
        )
        if int_slew == 0 and v["lib_slew_internal"] == 0 and v["cap"] == 0 and v["lib_fanout"] == 0:
            print(f"  ==> Electrical closure achieved on pass {it}!", flush=True)
            break

    print(f"\n[Final] Running full 3-RC extraction + 9-corner parallel STA ({time.perf_counter()-t_all:.1f}s elapsed)...", flush=True)
    subprocess.run(
        [
            sys.executable,
            str(HERE / "signoff.py"),
            "--internal-only",
            "--build", str(build),
            "--out", str(out / "signoff"),
            "--odb", str(out / "chip_top.odb"),
            "--def-file", str(out / "chip_top.def"),
            "--sdc", str(out / "chip_top.sdc"),
            "--threads", str(args.threads),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
