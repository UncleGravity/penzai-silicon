"""OpenROAD steps and local clock, antenna and pad fixes for Shohin."""

import subprocess
from pathlib import Path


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
