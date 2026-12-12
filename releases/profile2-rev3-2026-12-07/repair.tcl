# Only replay on the verified first-pass database using replay.py.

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
if {$stage == 1} {
    # Restore pad locks, balance protection and drive long connections locally.
    foreach id {702 393 315 307 314 550 552 308 225 553 554 555 556 557 743 561 310 578 577 748 583 585 237 609 610} {
        set inst [$block findInst ANTENNA_$id]
        if {[[$inst getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Wrong cell $id"}
        odb::dbInst_destroy $inst
    }
    foreach name {_25749_ _31274_ _36772_ _36792_} {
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
    replace_cell {_24853_} gf180mcu_as_sc_mcu7t3v3__aoi21b_4
    replace_cell {_24862_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_25137_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_25270_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_25335_} gf180mcu_as_sc_mcu7t3v3__oai21_4
    replace_cell {_27807_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_27922_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28133_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28236_} gf180mcu_as_sc_mcu7t3v3__aoi21_4
    replace_cell {_28677_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_28888_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_29522_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_29531_} gf180mcu_as_sc_mcu7t3v3__nor2b_4
    replace_cell {_29735_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_31650_} gf180mcu_as_sc_mcu7t3v3__oai21_4
    replace_cell {_31680_} gf180mcu_as_sc_mcu7t3v3__oai22_4
    replace_cell {_36727_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_36730_} gf180mcu_as_sc_mcu7t3v3__aoi211_4
    replace_cell {_36868_} gf180mcu_as_sc_mcu7t3v3__mux2_4
    replace_cell {_43397_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_43987_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_44564_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {_44575_} gf180mcu_as_sc_mcu7t3v3__nor2_4
    replace_cell {fanout2512} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2544} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2922} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2931} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2935} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2943} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2948} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2952} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2960} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout2965} gf180mcu_as_sc_mcu7t3v3__buff_4
    replace_cell {fanout5608} gf180mcu_as_sc_mcu7t3v3__buff_4
    proc protect {id index x y} {
        global block
        set net [$block findNet net$id]
        if {[llength [$net getITerms]] >= 10} {error "No spare loads on net$id"}
        set diode [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__diode_2] eco_ant_${id}_$index]
        $diode setLocation $x $y
        $diode setPlacementStatus PLACED
        [$diode findITerm DIODE] connect $net
    }
    protect 2922 1 1702400 2626400
    [$block findInst ANTENNA_598] setLocation 3788960 1756160
    protect 2952 1 1205120 2516640
    protect 2952 2 1202880 2516640
    protect 2952 3 1200640 2516640
    split_loads 2544 6774880 1481760 {_32442_/A _31329_/A ANTENNA_582/DIODE}
} else {
    # Repair the final slow net, a Metal2 notch and two antenna branches.
    replace_cell fanout5563 gf180mcu_as_sc_mcu7t3v3__buff_4
    odb::dbWire_destroy [[$block findNet _03457_] getWire]

    proc add_protection {netname index x y} {
        global block
        set net [$block findNet $netname]
        if {[llength [$net getITerms]] >= 10} {error "No spare loads on $netname"}
        set diode [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__diode_2] eco_protect_${netname}_$index]
        $diode setLocation $x $y
        $diode setPlacementStatus PLACED
        [$diode findITerm DIODE] connect $net
    }
    add_protection _18862_ 1 6844320 2022720
    add_protection _18862_ 2 6842080 2022720
    split_loads 2935 3765440 1756160 {_34735_/A _35223_/A _34487_/A _34986_/A ANTENNA_598/DIODE}
    add_protection net2935 1 3760960 1756160
    add_protection net2935 2 3758720 1756160
    add_protection net2935 3 3756480 1756160
}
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

set expected [expr {$stage == 1 ? 2 : 0}]
if {$ant != $expected || [file size drt.drc] || [file size raw.rpt]} {
    error "Unexpected route, antenna or fanout result at stage $stage"
}
