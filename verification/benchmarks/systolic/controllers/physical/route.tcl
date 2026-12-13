# SPDX-License-Identifier: Apache-2.0
# Run in a build directory containing mapped.v, with PDK and TOP exported.
set dir [file normalize [file dirname [info script]]]
set lib gf180mcu_as_sc_mcu7t3v3
set ref $::env(PDK)/libs.ref/$lib
read_lef $ref/techlef/${lib}__nom.tlef
read_lef $ref/lef/$lib.lef
read_liberty $ref/lib/${lib}__ss_125C_3v00.lib
read_verilog mapped.v
link_design $::env(TOP)
read_sdc $dir/row.sdc
set strict [expr {[info exists ::env(BLOCK_STRICT)] && $::env(BLOCK_STRICT)}]
# Rebuild the buffer trees from placement under the tighter fanout target.
if {$strict} {remove_buffers}
set_dont_use [list ${lib}__dlybuff_* ${lib}__dyn_dfxtp_2 ${lib}__dlxf* ${lib}__hcf_7]
initialize_floorplan -utilization 35 -aspect_ratio 1.0 -core_space 8 -site unithd
foreach layer {Metal1 Metal2 Metal3 Metal4} {
    make_tracks $layer -x_offset 0.28 -y_offset 0.28 -x_pitch 0.56 -y_pitch 0.56
}
make_tracks Metal5 -x_offset 0.45 -y_offset 0.45 -x_pitch 0.90 -y_pitch 0.90
set_routing_layers -signal Metal2-Metal5 -clock Metal2-Metal5
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
tapcell -distance 20 -tapcell_master ${lib}__tap_2 -endcap_master ${lib}__tap_2
add_global_connection -net VDD -pin_pattern {^(VDD|VNW)$} -power
add_global_connection -net VSS -pin_pattern {^(VSS|VPW)$} -ground
global_connect
set_voltage_domain -name CORE -power VDD -ground VSS
define_pdn_grid -name grid -voltage_domains CORE -pins {Metal5}
add_pdn_stripe -grid grid -layer Metal1 -width 0.6 -followpins
add_pdn_stripe -grid grid -layer Metal4 -width 1.6 -pitch 50.4 -spacing 2.88 -offset 12
add_pdn_stripe -grid grid -layer Metal5 -width 1.6 -pitch 50.4 -spacing 2.88 -offset 12
add_pdn_connect -grid grid -layers {Metal1 Metal4}
add_pdn_connect -grid grid -layers {Metal4 Metal5}
pdngen
place_pins -hor_layers Metal3 -ver_layers Metal2
global_placement -density 0.47 -routability_driven
estimate_parasitics -placement
if {$strict} {
    repair_design -slew_margin 25 -cap_margin 25
    set tree_args {-sink_clustering_size 6 -distance_between_buffers 140}
} else {
    repair_design -slew_margin 15 -cap_margin 20
    set tree_args {}
}
detailed_placement
clock_tree_synthesis -buf_list [list ${lib}__clkbuff_4 ${lib}__clkbuff_8] \
    -root_buf ${lib}__clkbuff_8 -sink_clustering_enable {*}$tree_args -repair_clock_nets
set_propagated_clock [all_clocks]
detailed_placement
estimate_parasitics -placement
if {$strict} {
    # Small register banks have many short paths from the shared result bus.
    set hold_limit [expr {$::env(TOP) eq "prior_bank" ? 85 : 35}]
    repair_timing -hold -hold_margin 0.60 -max_buffer_percent $hold_limit
} else {
    repair_timing -hold -hold_margin 0.35 -max_buffer_percent 30
}
detailed_placement
global_connect
check_placement
write_db placed.odb
global_route -congestion_iterations 25
if {$strict} {
    estimate_parasitics -global_routing
    global_route -start_incremental
    repair_design -slew_margin 15 -cap_margin 20
    repair_timing -hold -hold_margin 0.35 -max_buffer_percent $hold_limit
    detailed_placement
    global_route -end_incremental
    repair_antennas ${lib}__diode_2 -iterations 4 -ratio_margin 30
    global_connect
    check_placement
}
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
