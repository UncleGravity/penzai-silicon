# SPDX-License-Identifier: Apache-2.0
set lib gf180mcu_as_sc_mcu7t3v3
set ref $::env(PDK)/libs.ref/$lib
read_liberty [lindex [glob $ref/lib/${lib}__$::env(CORNER)_*.lib] 0]
read_verilog routed.v
link_design $::env(TOP)
read_sdc [file dirname [info script]]/row.sdc
set_propagated_clock [all_clocks]
if {![info exists ::env(BLOCK_SPEF)]} {set ::env(BLOCK_SPEF) routed.spef}
read_spef $::env(BLOCK_SPEF)
check_setup -verbose
report_parasitic_annotation -report_unannotated
report_worst_slack -max -digits 5
report_worst_slack -min -digits 5
report_check_types -clock_gating_setup -clock_gating_hold -min_pulse_width -digits 5
report_check_types -max_capacitance -max_slew -max_fanout -violators -no_line_splits -digits 5
foreach path {min max} {
    report_checks -path_delay $path -fields {slew capacitance fanout} -format full_clock -digits 5
}
