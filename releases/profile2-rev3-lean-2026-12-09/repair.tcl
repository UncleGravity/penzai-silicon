set block [ord::get_db_block]
set_propagated_clock [all_clocks]
remove_fillers
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5
global_route -start_incremental

# Drop only the redundant diode loads from this checkpoint.
foreach id {220 521 522 541 542 543 540 365 373 374 535 393 396 397 135 136 537 400 404 368 369 145 418 364} {
    set i [$block findInst ANTENNA_${id}]
    if {[[$i getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {
        error "Unexpected diode master at ANTENNA_${id}"
    }
    odb::dbInst_destroy $i
}

# ANTENNA_146 protects net5153. Move two sinks to its existing parent buffer.
set branch [$block findInst fanout5154]
if {[[$branch getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__buff_2"} {error "Not a buffer"}
set parent [[$branch findITerm A] getNet]
set child [[$branch findITerm Y] getNet]
if {[$parent getName] ne "net155" || [$child getName] ne "net5153"} {error "Mismatched branch"}
foreach pair {_34609_/D _39769_/B} {
 lassign [split $pair /] cell port
 set pin [[$block findInst $cell] findITerm $port]
 if {[$pin getNet] ne $child} {error "Mismatched endpoint"}
 $pin disconnect
 $pin connect $parent
}
detailed_placement
global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose
detailed_route -droute_end_iter 64 -or_seed 42 -drc_report_iter_step 4 -verbose 1 -output_drc drt.drc
if {![design_is_routed -verbose]} {error "Incomplete route"}
set ant [check_antennas -report_file antenna.rpt]
report_check_types -max_fanout -violators -no_line_splits > fanout.rpt
filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_16 gf180mcu_as_sc_mcu7t3v3__fillcap_8 gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
foreach rail {VDD VSS DVDD DVSS} {
    check_power_grid -net $rail -dont_require_terminals -error_file "${rail}-pg.rpt"
}
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v
set status [open local-checks.txt w]
puts $status "$ant [file size drt.drc] [file size fanout.rpt]"
close $status
