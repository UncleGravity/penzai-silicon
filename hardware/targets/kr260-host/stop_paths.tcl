# Offline audit of the routed checkpoint. Preserve the production settings.
set dcp [lindex $argv 0]
open_checkpoint $dcp
config_timing_analysis -enable_preset_clear_arcs true -disable_flight_delays false -ignore_io_paths false
set sources [get_cells -hier -filter {NAME =~ */u_bridge/asic_rst_n_reg* && REF_NAME =~ FD*}]
set sockets [get_cells -hier -filter {NAME =~ */u_host/link_rst_n_reg* && REF_NAME =~ FD*}]
if {[llength $sockets]!=1} {error "missing reset pin register"}
set enables [get_cells -hier -filter {NAME =~ */u_bridge/if_enable_req_reg* && REF_NAME =~ FD*}]
set launches [get_cells -hier -filter {NAME =~ */u_host/link_clock_*_reg && REF_NAME =~ FD*}]
puts "CTRL sources $sources enable $enables launches $launches"
puts "Candidates [get_cells -hier -filter {REF_NAME =~ FD* && (NAME =~ */*rst_n* || NAME =~ */*reset_sync* || NAME =~ */*if_enable*)}]"
foreach corner {Slow Fast} {
    set other [expr {$corner eq "Slow" ? "Fast" : "Slow"}]
    config_timing_corners -corner $corner -delay_type min_max
    config_timing_corners -corner $other -delay_type none
    foreach delay {max min} {
        set opts [list -delay_type $delay -max_paths 2 -nworst 1 -path_type full_clock_expanded -input_pins]
        set name "stop-$corner-$delay"
        report_timing -fall_to [get_ports reset_n] {*}$opts -file $name-any.rpt
        if {[llength $sources] > 0} {
            report_timing -from $sockets -fall_to [get_ports reset_n] {*}$opts -file $name-reset.rpt
            report_timing -from $sockets -rise_to [get_ports reset_n] {*}$opts -file $name-release.rpt
            report_timing -from $sources -to $sockets {*}$opts -file $name-register.rpt
        }
        foreach cell $launches {
            set branch [lindex [split $cell /] end]
            report_timing -from [concat $sources $enables] -through [get_pins $cell/CLR] -fall_to [get_ports link_clk] {*}$opts -file $name-$branch.rpt
        }
    }
}
close_design
