# Restricted to the input ODB and views checked by replay.py.
set_propagated_clock [all_clocks]
set sta_report_default_digits 7
set block [ord::get_db_block]
# Antenna repair may clear the original locks without moving the pads.
foreach inst [$block getInsts] {
    if {[string match gf180mcu_ocd_io__* [[$inst getMaster] getName]] && [$inst getPlacementStatus] eq "PLACED"} {
        $inst setPlacementStatus FIRM
    }
}
remove_fillers
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5
global_route -start_incremental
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
proc add_protection {netname index x y} {
    global block
    set net [$block findNet $netname]
    if {[llength [$net getITerms]] >= 10} {error "No spare loads on $netname"}
    set diode [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__diode_2] eco_protect_${netname}_$index]
    $diode setLocation $x $y
    $diode setPlacementStatus PLACED
    [$diode findITerm DIODE] connect $net
}
if {$stage == 1} {
    # Resize long nets and split two branches to stay within nine loads.
    foreach id {327 326 500 685 502 686 506 511 516 690 534 536 541 699 560 568 567 572 735} {
        set inst [$block findInst ANTENNA_$id]
        if {[[$inst getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Wrong cell $id"}
        odb::dbInst_destroy $inst
    }
    foreach name {_25632_ _36772_ _36792_} {
        set driver [$block findInst $name]
        lassign [$driver getLocation] x y
        set oldpin [$driver findITerm Y]
        set net [$oldpin getNet]
        set buf [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_4] eco_nor$name]
        $buf setLocation [expr {$x+11200}] $y
        $buf setPlacementStatus PLACED
        set local [odb::dbNet_create $block eco_nor_stub$name]
        $oldpin disconnect
        $oldpin connect $local
        [$buf findITerm A] connect $local
        [$buf findITerm Y] connect $net
    }
    replace_cell {_22643_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_22749_} gf180mcu_as_sc_mcu7t3v3__oai22_4
    replace_cell {_24853_} gf180mcu_as_sc_mcu7t3v3__aoi21b_4
    replace_cell {_25137_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_25281_} gf180mcu_as_sc_mcu7t3v3__and2_4
    replace_cell {_25335_} gf180mcu_as_sc_mcu7t3v3__oai21_4
    replace_cell {_26465_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_27485_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_27807_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_27827_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_27922_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28133_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28236_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_28342_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28677_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28888_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_29400_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_29522_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_29531_} gf180mcu_as_sc_mcu7t3v3__nor2b_4
    replace_cell {_29735_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_30798_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_31426_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_31680_} gf180mcu_as_sc_mcu7t3v3__oai22_4
    replace_cell {_33158_} gf180mcu_as_sc_mcu7t3v3__oai211_4
    replace_cell {_36727_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_36730_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_37124_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_43231_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_43242_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {fanout2522} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2546} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2919} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2923} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2945} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2953} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2957} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2966} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout5552} gf180mcu_as_sc_mcu7t3v3__buff_4
    split_loads 1305 2376640 2673440 {_44367_/A _44362_/A _44355_/B ANTENNA_688/DIODE ANTENNA_687/DIODE}
    split_loads 2526 6629280 1254400 {_32448_/A _32117_/A _31333_/A _32222_/A _31905_/A ANTENNA_691/DIODE ANTENNA_692/DIODE ANTENNA_693/DIODE}
} elseif {$stage == 2} {
    # Repair six antenna nets, slow loads and four short hold paths.
    add_protection _16998_ 1 1706880 972160
    add_protection _16998_ 2 1704640 972160
    add_protection net1305 1 2374400 2665600
    add_protection net1305 2 2372160 2665600
    add_protection net1728 1 6799520 2218720
    add_protection net1728 2 6797280 2218720
    split_loads 2546 6230560 1121120 {_32170_/A _32064_/A _31954_/A _31796_/A _32266_/A}
    add_protection net2546 1 5961760 2579360
    add_protection net2546 2 5959520 2579360
    split_loads 2849 4580800 2524480 {_42642_/B _31596_/A _31466_/A _31465_/A _31463_/A _31394_/A _31392_/A}
    add_protection net2849 1 3315200 2524480
    add_protection net2849 2 4578560 2524480
    add_protection net2945 1 1400000 2508800
    add_protection net2945 2 1397760 2508800


    replace_cell fanout2746 gf180mcu_as_sc_mcu7t3v3__buff_4
    # Drive the long data lines next to the launching Q. Preserve existing antenna protection on the long net.
    foreach src {_49165_ _49166_} {
        set inst [$block findInst $src]
        set pin [$inst findITerm Q]
        set net [$pin getNet]
        set buf [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_4] request_driver$src]
        set stub [odb::dbNet_create $block request_local$src]
        lassign [$inst getLocation] x y
        $buf setLocation [expr {$x - 22400}] $y
        $buf setPlacementStatus PLACED
        $pin disconnect
        $pin connect $stub
        [$buf findITerm A] connect $stub
        [$buf findITerm Y] connect $net
    }
    # Four min-delay endpoints below 80 ps. Keep the extra delay on D only.
    foreach dst {_48581_ _47898_ _47948_ _47947_} {
        set inst [$block findInst $dst]
        set pin [$inst findITerm D]
        set net [$pin getNet]
        set buf [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_2] min_delay$dst]
        set stub [odb::dbNet_create $block min_data$dst]
        lassign [$inst getLocation] x y
        $buf setLocation [expr {$x - 11200}] $y
        $buf setPlacementStatus PLACED
        $pin disconnect
        $pin connect $stub
        [$buf findITerm A] connect $net
        [$buf findITerm Y] connect $stub
    }
} elseif {$stage == 3} {
    # Neighboring SRAM request bit after the second incremental route.
    foreach src {_49164_} {
        set inst [$block findInst $src]
        set pin [$inst findITerm Q]
        set net [$pin getNet]
        set buf [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_4] request_driver$src]
        set stub [odb::dbNet_create $block request_local$src]
        lassign [$inst getLocation] x y
        $buf setLocation [expr {$x - 22400}] $y
        $buf setPlacementStatus PLACED
        $pin disconnect
        $pin connect $stub
        [$buf findITerm A] connect $stub
        [$buf findITerm Y] connect $net
    }
} else {error "Unknown repair stage"}
detailed_placement
global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose
detailed_route -droute_end_iter 64 -or_seed 42 -drc_report_iter_step 4 -verbose 1 -output_drc drt.drc
if {![design_is_routed -verbose]} {error "Unrouted nets"}
set ant [check_antennas -report_file antenna.rpt]
puts "ANTENNA CHECK $ant"
report_check_types -max_fanout -violators -no_line_splits > raw.rpt

filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_16 gf180mcu_as_sc_mcu7t3v3__fillcap_8 gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
foreach rail {VDD VSS DVDD DVSS} {check_power_grid -net $rail -dont_require_terminals -error_file "${rail}-pg.rpt"}
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v

# Six antenna nets are expected only on the first intermediate checkpoint.
set expected [expr {$stage == 1 ? 6 : 0}]
if {$ant != $expected || [file size drt.drc] || [file size raw.rpt]} {
    error "Unexpected antenna, route or fanout result at stage $stage"
}
