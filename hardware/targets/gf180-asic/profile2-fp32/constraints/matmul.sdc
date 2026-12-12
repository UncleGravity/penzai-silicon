# Full-pad feasibility fixture: zero external flight and provisional 5 pF loads.
# This is not a complete host/PCB timing contract or a pad-slew waiver.
current_design $::env(DESIGN_NAME)
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
create_clock -name link -period 40 -waveform {0 23} [get_ports clk_PAD]
create_clock -name host_forward -period 40 -waveform {20 40}
create_clock -name host_return -period 40 -waveform {0 20}
set forward [get_ports {input_PAD[0] input_PAD[1]}]
for {set bit 0} {$bit < 32} {incr bit} {
    lappend forward {*}[get_ports [format {bidir_PAD[%d]} $bit]]
}
set returns {}
foreach bit {32 33 34 35 36 37 38 39 40 41 43} {
    lappend returns {*}[get_ports [format {bidir_PAD[%d]} $bit]]
}
if {[llength $forward] != 34 || [llength $returns] != 11} {
    error "Matrix timing pin groups do not match the fixed CoB interface"
}
set_input_delay -min 0 -clock host_forward $forward
set_input_delay -max 0 -clock host_forward $forward
set_input_transition 0.5 $forward
set_input_transition 0.5 [get_ports clk_PAD]
set_input_transition 0.5 [get_ports rst_n_PAD]
set_output_delay -min 0 -clock host_return $returns
set_output_delay -max 0 -clock host_return $returns
set_load 5 $returns
set_clock_uncertainty 0.25 [all_clocks]
set_clock_transition 0.5 [get_clocks link]
# Reserved inputs do not control this image.
set_case_analysis 0 [get_ports {input_PAD[2] input_PAD[3]}]
set_case_analysis 1 [get_ports {bidir_PAD[44]}]
# Only raw reset is excepted. The two sampler flops and reset distribution stay
# timed. Required startup: reset low for >=3 rising edges; host supplies four.
set_false_path -from [get_ports rst_n_PAD]
set_max_fanout 9 [current_design]
set_max_transition 1.5 [current_design]
set_timing_derate -early 0.95
set_timing_derate -late 1.05
if {[info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS)} {
    unset_propagated_clock [get_clocks link]
} else {
    set_propagated_clock [get_clocks link]
}
