# SPDX-License-Identifier: Apache-2.0
# Re-read the routed block for one RC corner. Keep top-level supply pins in
# the ODB and SPEF. Functional cells use implicit supplies in Verilog.
set dir [file normalize [file dirname [info script]]]
set lib gf180mcu_as_sc_mcu7t3v3
set rc $::env(BLOCK_RC)
if {$rc ni {min nom max}} {error "Expected min, nom or max"}
set suffix [expr {$rc eq "nom" ? "" : "-$rc"}]
read_liberty $::env(PDK)/libs.ref/$lib/lib/${lib}__ss_125C_3v00.lib
read_db routed.odb
define_process_corner -ext_model_index 0 X
set_extraction_rules_file $::env(PDK)/libs.tech/librelane/rules.openrcx.gf180mcuD.$rc
extract_parasitics
set ::env(BLOCK_SPEF) routed${suffix}.spef
write_spef $::env(BLOCK_SPEF)
if {$rc eq "nom"} {
    set block [ord::get_db_block]
    foreach net {VDD VSS} {
        set term [$block findBTerm $net]
        if {$term ne "NULL"} {odb::dbBTerm_destroy $term}
    }
    write_verilog -remove_cells [list ${lib}__tap_2] routed.v
}
foreach corner {ss tt ff} {
    set ::env(CORNER) $corner
    set report "${corner}${suffix}.rpt"
    exec sta -no_splash -no_init -exit $dir/route_sta.tcl > $report 2>@1
    set fp [open $report r]
    set text [read $fp]
    close $fp
    if {[regexp {Error:|Warning:} $text]} {
        error "Check $report for timing setup errors"
    }
}
