# Recreate the pad-side BUFF_8 after the four small delay cells. The
# unstaggered flow added this driver when repairing the long core net.
# Place a compact, legalizable row near each north pad, leaving the long
# input net free for resizer buffering. Lengths are in micrometres.
set dbu [$block getDbUnitsPerMicron]
set master [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_8]
foreach bit {0 4 5 6} {
    set pad [$block findInst [format {bidir\[%d\].pad} [expr {32+$bit}]]]
    set box [$pad getBBox]
    set center [expr {([$box xMin]+[$box xMax])/2}]
    set y [expr {[$box yMin]-110*$dbu}]
    for {set j 0} {$j < 4} {incr j} {
        set name [format {i_chip_core.return_bit\[%d\].delayed.stage\[%d\].return_delay_cell} $bit $j]
        set cell [$block findInst $name]
        if {$cell eq "NULL" || [[$cell getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__dlybuff_4"} {
            error "Missing or changed return delay stage $name"
        }
        $cell setLocation [expr {$center+($j-2)*10*$dbu}] $y
    }
    set pin [$cell findITerm Y]
    set net [$pin getNet]
    if {[$block findInst return_drive_$bit] ne "NULL"} {continue}
    if {$net ne [[$pad findITerm A] getNet] || [llength [$net getITerms]] != 2} {
        error "Review the driver and loads on return bit $bit before buffering"
    }
    set driver [odb::dbInst_create $block $master return_drive_$bit]
    set stub [odb::dbNet_create $block return_stub_$bit]
    $pin disconnect
    $pin connect $stub
    [$driver findITerm A] connect $stub
    [$driver findITerm Y] connect $net
    $driver setLocation [expr {$center+20*$dbu}] $y
    $driver setPlacementStatus PLACED
}
