# SPDX-License-Identifier: Apache-2.0
set lib gf180mcu_as_sc_mcu7t3v3
set dir [file dirname [info script]]
read_liberty $::env(PDK)/libs.ref/$lib/lib/${lib}__tt_025C_3v30.lib
read_verilog $::env(GATES)
link_design $::env(TOP)
# Use a single nominal operating point, independent of timing-repair settings.
set ::env(BLOCK_STRICT) 0
read_sdc $dir/physical/row.sdc
set_input_transition 0.15 [get_ports clk]
if {[file exists routed.spef]} {
  set_propagated_clock [all_clocks]
  read_spef routed.spef
}
read_vcd -scope $::env(SCOPE) $::env(VCD)
report_activity_annotation
report_power -digits 8
report_power -instances [get_cells *] -digits 8 > $::env(POWER)
if {[info exists ::env(ARRIVALS)]} { source $dir/arrivals.tcl }
