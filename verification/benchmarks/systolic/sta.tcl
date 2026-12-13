# SPDX-License-Identifier: Apache-2.0
read_liberty $::env(LIB)
read_verilog $::env(OUT)/mapped.v
link_design shohin_pe
create_clock -name clk -period 40 -waveform {0 23} [get_ports clk]
set_clock_transition 0.15 [get_clocks clk]
set_input_transition 0.2 [all_inputs -no_clock]
set_input_delay -clock clk -max 4 [all_inputs -no_clock]
set_input_delay -clock clk -min 0.5 [all_inputs -no_clock]
set_output_delay -clock clk -max 4 [all_outputs]
set_output_delay -clock clk -min 0 [all_outputs]
set_load 0.020 [all_outputs]
check_setup -verbose
report_worst_slack -max -digits 5
report_worst_slack -min -digits 5
report_check_types -max_slew -max_capacitance -violators
report_checks -path_delay max -fields {slew capacitance fanout}
if {[info exists ::env(VCD)]} {
  read_vcd -scope tb/dut $::env(VCD)
  report_activity_annotation
  report_power -digits 7
}
