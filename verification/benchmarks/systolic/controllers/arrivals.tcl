# SPDX-License-Identifier: Apache-2.0
# Apply after timing reports. Stimulus is driven on the falling clock.
if {$::env(TOP) eq "tile_mac"} {
    set_input_delay -clock clk -clock_fall 0 [all_inputs -no_clock]
} else {
    set_input_delay -clock clk 0 [all_inputs -no_clock]
}
set sta_report_default_digits 6
report_worst_slack -max
foreach n {CLK Y Q} {
    foreach p [get_pins -hierarchical */$n] {
        puts "PIN [get_full_name $p]"
        report_arrival $p
        if {$n eq "CLK"} { report_slews $p }
    }
}
