# SPDX-License-Identifier: Apache-2.0
create_clock -name clk -period 40 -waveform {0 23} [get_ports clk]
set_clock_transition 0.15 [get_clocks clk]
set_input_transition 0.2 [all_inputs -no_clock]
set_input_delay -clock clk -max 4 [all_inputs -no_clock]
set_input_delay -clock clk -min 0.5 [all_inputs -no_clock]
set_output_delay -clock clk -max 4 [all_outputs]
set_output_delay -clock clk -min 0 [all_outputs]
set_load 0.020 [all_outputs]
set_clock_gating_check -setup 0.1 -hold 0.1
# Optional release-like block sensitivity, excluding package and pad delays.
if {[info exists ::env(BLOCK_STRICT)] && $::env(BLOCK_STRICT)} {
    set_input_transition 0.15 [get_ports clk]
    set_max_fanout 9 [current_design]
    set_max_transition 1.5 [current_design]
    set_clock_uncertainty 0.25 [all_clocks]
    set_timing_derate -early 0.95
    set_timing_derate -late 1.05
}
