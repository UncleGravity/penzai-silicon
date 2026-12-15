# Apply a site list to the routed database. Only reclaim filler sites.
remove_fillers
set block [ord::get_db_block]
global_route -start_incremental
proc stage_cell {idx master x y orient} {
    global block stage
    set type [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__$master]
    set name eco_${stage}_$idx
    if {[$block findInst $name] ne "NULL"} {error "Duplicate ECO cell $name"}
    set inst [odb::dbInst_create $block $type $name]
    $inst setOrient $orient
    $inst setLocation $x $y
    $inst setPlacementStatus PLACED
    return $inst
}
proc source_net {name} {
    global block
    set net [$block findNet $name]
    if {$net eq "NULL"} {error "No net $name"}
    return $net
}
proc protect {name idx x y ori} {
    set net [source_net $name]
    if {[llength [$net getITerms]] >= 10} {error "No spare loads on $name"}
    set i [stage_cell $idx diode_2 $x $y $ori]
    [$i findITerm DIODE] connect $net
}
proc branch {name idx driver x y ori endpoints} {
    global block
    set parent [source_net $name]
    set i [stage_cell $idx $driver $x $y $ori]
    set child [odb::dbNet_create $block "[$i getName]_net"]
    [$i findITerm A] connect $parent
    [$i findITerm Y] connect $child
    foreach p $endpoints {
        lassign [split $p /] inst port
        set term [[$block findInst $inst] findITerm $port]
        if {[$term getNet] ne $parent} {error "Wrong net on $p"}
        if {[[$term getMTerm] getIoType] ne "INPUT"} {error "Not an input $p"}
        $term disconnect
        $term connect $child
    }
}
proc upgrade {name expected master x y ori} {
    global block
    set i [$block findInst $name]
    if {[[$i getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__$expected"} {error "Wrong driver $name"}
    replace_cell $name gf180mcu_as_sc_mcu7t3v3__$master
    $i setOrient $ori
    $i setLocation $x $y
}
proc relocate {name expected x y ori} {
    global block
    set i [$block findInst $name]
    if {[[$i getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__$expected"} {error "Wrong driver $name"}
    $i setOrient $ori
    $i setLocation $x $y
}
