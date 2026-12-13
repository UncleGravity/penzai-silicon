# SPDX-License-Identifier: Apache-2.0
# Run on a copy of the strict route. Restore the same SDC and routing stack.
set dir [file normalize [file dirname [info script]]]
set lib gf180mcu_as_sc_mcu7t3v3
set ref $::env(PDK)/libs.ref/$lib
set original [file normalize $::env(SOURCE_BLOCK)]
if {$original eq [pwd] || [file exists routed.odb]} {error "Use a fresh destination directory"}
if {![info exists ::env(BLOCK_STRICT)] || !$::env(BLOCK_STRICT)} {error "Set BLOCK_STRICT=1"}
read_liberty $ref/lib/${lib}__ss_125C_3v00.lib
read_db $original/routed.odb
read_sdc $dir/row.sdc
set_propagated_clock [all_clocks]
set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal5
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set block [ord::get_db_block]
set old [dict create]
foreach inst [$block getInsts] {
    dict set old $inst [list [$inst getMaster] [$inst getLocation] [$inst getOrient]]
}
# Repair the antenna issue and strengthen only Y drivers flagged at SS/max RC.
check_antennas -report_file pre_ant.rpt
repair_antennas ${lib}__diode_2 -diode_only -iterations 1
set fp [open $original/ss-max.rpt r]
set in_slew 0
set updates {}
while {[gets $fp line] >= 0} {
    if {[string match "max *" $line]} {set in_slew [expr {$line eq "max slew"}]}
    if {$in_slew && [regexp {^([^ ]+)/Y +.*\(VIOLATED\)} $line -> name]} {
        lappend updates $name
    }
}
close $fp
foreach name [lsort -unique $updates] {
    set cell [get_cells $name]
    set from [get_property $cell ref_name]
    if {![regsub {_2$} $from _4 to]} {error "No stronger candidate for $name ($from)"}
    puts "ECO $name from $from to $to"
    replace_cell $cell $to
}
detailed_placement
check_placement
global_connect
# Reopen wires touched by resizing, site legalization or the new diode.
set changed 0
set nets {}
foreach inst [$block getInsts] {
    if {[dict exists $old $inst] && [list [$inst getMaster] [$inst getLocation] [$inst getOrient]] eq [dict get $old $inst]} {continue}
    incr changed
    foreach term [$inst getITerms] {
        set net [$term getNet]
        if {$net ne "NULL" && ![$net isSpecial]} {dict set nets $net true}
    }
}
if {![dict size $nets]} {error "No repairs applied"}
puts "ECO rewire $changed moved/resized cells and [dict size $nets] nets"
foreach net [dict keys $nets] {
    set wire [$net getWire]
    if {$wire ne "NULL"} {odb::dbWire_destroy $wire}
}
global_route -congestion_iterations 25
detailed_route -output_drc drc.rpt -droute_end_iter 30 -drc_report_iter_step 5
write_db routed.odb
check_placement
check_power_grid -net VDD
check_power_grid -net VSS
report_wire_length -detailed_route -summary
check_antennas -report_file antenna.rpt
report_design_area
set fp [open metrics.txt w]
set block [ord::get_db_block]
set units [$block getDbUnitsPerMicron]
set core [$block getCoreArea]
set area 0.0
foreach inst [$block getInsts] {
    set master [$inst getMaster]
    if {[$master getName] ne "${lib}__tap_2"} {
        set area [expr {$area + double([$master getWidth])*[$master getHeight]}]
    }
}
puts $fp "area_um2 [expr {$area / $units / $units}]"
puts $fp "core_um2 [expr {double([$core dx])*[$core dy] / $units / $units}]"
close $fp
source $dir/sweep.tcl
