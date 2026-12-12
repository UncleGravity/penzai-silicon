# Keep previously placed cells visible to the antenna diode site's occupancy search.
# OpenROAD normally enables this protection only for repairs after detailed routing.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
check_placement

set block [ord::get_db_block]
set original_status [dict create]
set original_geometry [dict create]
# Preserve the archived router's handling of movable cells. The OpenROAD
# version with the diamond legalizer is the one that can move FIRM cells.
set protect_all [expr {[string first "-use_diamond_legalizer" [info body detailed_placement]] >= 0}]
set protected_count 0
foreach inst [$block getInsts] {
    set status [$inst getPlacementStatus]
    dict set original_status $inst $status
    if {$protect_all || $status in {FIRM LOCKED COVER}} {
        dict set original_geometry $inst [list [$inst getLocation] [$inst getOrient]]
    }
    if {$status eq "PLACED"} {
        $inst setPlacementStatus FIRM
        incr protected_count
    }
}
puts "Protecting $protected_count movable cells during antenna repair"

set diode [lindex [split $::env(DIODE_CELL) "/"] 0]
set args [list $diode -iterations $::env(GRT_ANTENNA_REPAIR_ITERS) -ratio_margin $::env(GRT_ANTENNA_REPAIR_MARGIN)]
append_if_flag args GRT_ALLOW_CONGESTION -allow_congestion
append_if_flag args GRT_ANTENNA_REPAIR_JUMPER_ONLY -jumper_only
append_if_flag args GRT_ANTENNA_REPAIR_DIODE_ONLY -diode_only
log_cmd repair_antennas {*}$args

# Recent router versions can move or mirror a cell even when it was marked
# FIRM above. Restore its row, orientation and exact location before the new
# diodes are legalized. Rebuild guides on the affected nets only.
set moved {}
dict for {inst geometry} $original_geometry {
    if {[list [$inst getLocation] [$inst getOrient]] ne $geometry} {
        set status [dict get $original_status $inst]
        if {!$protect_all || $status ni {PLACED FIRM} || ![[$inst getMaster] isCore]} {
            error "Antenna repair moved a fixed instance: [$inst getName]"
        }
        lappend moved $inst
    }
}
if {$protect_all && ([llength $moved] || [catch {check_placement}])} {
    set step_dir [file dirname $::env(SAVE_ODB)]
    write_db [file join $step_dir before-diode-legalization.odb]
    global_route -start_incremental
    foreach inst $moved {
        lassign [dict get $original_geometry $inst] location orient
        $inst setPlacementStatus PLACED
        $inst setOrient $orient
        $inst setLocation {*}$location
    }
    dict for {inst status} $original_status {
        # The search can demote an originally FIRM core cell. Pin every
        # original cell in place before legalizing the newly added diodes.
        set protected_status [expr {$status eq "PLACED" ? "FIRM" : $status}]
        if {[$inst getPlacementStatus] ne $protected_status} {
            $inst setPlacementStatus $protected_status
        }
    }
    set movable 0
    foreach inst [$block getInsts] {
        if {[dict exists $original_status $inst]} {continue}
        if {[[$inst getMaster] getName] ne $diode} {
            error "Unexpected new instance in antenna repair: [$inst getName]"
        }
        $inst setPlacementStatus PLACED
        incr movable
    }
    puts "Restored [llength $moved] instances and legalizing $movable antenna diodes"
    detailed_placement -use_diamond_legalizer
    check_placement -verbose
    set update_args [list -end_incremental]
    append_if_flag update_args GRT_ALLOW_CONGESTION -allow_congestion
    global_route {*}$update_args
}
dict for {inst status} $original_status {
    if {[dict exists $original_geometry $inst] &&
            [list [$inst getLocation] [$inst getOrient]] ne [dict get $original_geometry $inst]} {
        error "Antenna legalization moved a protected instance: [$inst getName]"
    }
    if {[$inst getPlacementStatus] ne $status} {$inst setPlacementStatus $status}
}
check_placement -verbose
if {![grt::have_routes]} {error "Antenna repair did not preserve global routes"}
set report [file join [file dirname $::env(SAVE_ODB)] protected-antenna-check.rpt]
puts "Global-route antenna violations after repair: [check_antennas -report_file $report]"

source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
estimate_parasitics -global_routing
write_views
