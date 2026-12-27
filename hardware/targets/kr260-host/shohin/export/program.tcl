set profile [lindex $argv 0]
if {$profile ni {bringup centered}} {error "Expected a P4 profile"}
set outdir [pwd]
open_checkpoint routed.dcp
if {[get_property PART [current_design]] ne "xck26-sfvc784-2LV-c"} {error "Unexpected FPGA part"}
config_timing_analysis -disable_flight_delays false -ignore_io_paths false
report_clocks -file clocks.rpt
report_route_status -file route.rpt
report_drc -file drc.rpt
report_datasheet -show_all_corners -sort_by port -file datasheet.rpt
report_timing_summary -delay_type min_max -report_unconstrained -file timing_summary.rpt
report_utilization -file utilization.rpt
report_io -file io.rpt
write_ibis -force host.ibs
source bridge_timing.tcl
write_bitstream -force shohin-$profile.bit
puts "Shohin P4 $profile from reviewed route"
