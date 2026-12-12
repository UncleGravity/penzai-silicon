# Vivado implementation fixture. Run after kr260_prepare.py; never programs a device.
# vivado -mode batch -source kr260.tcl -tclargs INPUT_DIR OUTPUT_DIR QUARTER_CYCLES
if {$argc != 3} {error "Expected INPUT_DIR OUTPUT_DIR QUARTER_CYCLES"}
lassign $argv input_dir output_dir quarter_cycles
set input_dir [file normalize $input_dir]
set output_dir [file normalize $output_dir]
if {![string is integer -strict $quarter_cycles] || $quarter_cycles < 1} {
    error "QUARTER_CYCLES must be positive"
}
if {[file exists [file join $output_dir project]]} {error "Use a fresh output directory"}
file mkdir $output_dir
set status_file [file join $output_dir status.txt]
proc status {value} {
    global status_file
    set f [open $status_file w]; puts $f $value; close $f
}
status RUNNING

# BEGIN EXTRA VERIFICATION
proc verify_bridge_clock_and_pg {report_path} {
    set f [open $report_path w]; puts $f "INCOMPLETE"; close $f
    set clock_pins [get_pins -hierarchical -filter {NAME =~ bridge/* && REF_PIN_NAME == C}]
    if {![llength $clock_pins]} {error "No implemented bridge register clock pins found"}
    set clock_names {}
    foreach pin $clock_pins {
        set clocks [get_clocks -of_objects $pin]
        if {[llength $clocks] != 1} {error "Expected one timing clock on $pin; got $clocks"}
        set period [get_property PERIOD $clocks]
        if {![string is double -strict $period] || abs($period - 10.0) > 0.001} {
            error "Bridge clock on $pin has period $period ns; expected 10 ns"
        }
        lappend clock_names [get_property NAME $clocks]
    }
    set clock_names [lsort -unique $clock_names]
    if {[llength $clock_names] != 1} {error "Bridge registers use different clocks: $clock_names"}
    set pg [get_ports if_power_good_n]
    if {[llength $pg] != 1 || [get_property PULLTYPE $pg] ne "PULLUP"} {
        error "if_power_good_n is missing its implemented PULLUP"
    }
    set evidence "PASS: [llength $clock_pins] bridge register clock pins use $clock_names at 10 ns; if_power_good_n PULLTYPE=PULLUP"
    set f [open $report_path w]; puts $f $evidence; close $f
    puts $evidence
}
# END EXTRA VERIFICATION

proc report_return_sampler {} {
    global output_dir
    set samplers [get_cells -hierarchical -filter {NAME =~ bridge/sampled_* && REF_NAME =~ FD*}]
    if {[llength $samplers] != 10} {error "Expected ten return sampler registers"}
    set f [open [file join $output_dir sampler-cells.tsv] w]
    puts $f "name\tref_name\tclock_pin\tclock_net\tis_c_inverted"
    foreach cell [lsort $samplers] {
        set pin [get_pins -of_objects $cell -filter {REF_PIN_NAME == C}]
        set inverted [get_property IS_C_INVERTED $cell]
        # Vivado returns a Verilog bit literal for this cell parameter.
        if {$inverted ni {1 true 1'b1}} {error "Return sampler is not falling-edge clocked: $cell"}
        puts $f "$cell\t[get_property REF_NAME $cell]\t$pin\t[get_nets -of_objects $pin]\t$inverted"
    }
    close $f
    set outputs [get_pins -of_objects $samplers -filter {REF_PIN_NAME == Q}]
    set inputs [get_pins -of_objects $samplers -filter {DIRECTION == IN && REF_PIN_NAME != C}]
    foreach delay {max min} {
        report_timing -from $outputs -delay_type $delay -max_paths 100 -nworst 2 -path_type full_clock_expanded -file [file join $output_dir sampler-internal-$delay.rpt]
        report_timing -from [all_registers -clock [get_clocks clk_pl_0]] -to $inputs -delay_type $delay -max_paths 100 -nworst 2 -path_type full_clock_expanded -file [file join $output_dir sampler-controls-$delay.rpt]
    }
    set f [open [file join $output_dir ps-clock-config.tsv] w]
    puts $f "property\tvalue"
    foreach property [lsort [list_property [get_ips host_ps]]] {
        if {[string match *PL0_REF_CTRL* $property] || [string match *IOPLL* $property]} {
            puts $f "$property\t[get_property $property [get_ips host_ps]]"
        }
    }
    close $f
}

proc build {} {
    global input_dir output_dir quarter_cycles
    set_param general.maxThreads 4
    create_project host_link [file join $output_dir project] -part xck26-sfvc784-2LV-c
    set_property target_language Verilog [current_project]
    add_files [list [file join $input_dir stream_link_host.sv] [file join $input_dir kr260_timing_top.sv]]
    add_files -fileset constrs_1 [file join $input_dir pins.xdc]
    set_property top kr260_timing_top [current_fileset]
    set_property generic "QUARTER_CYCLES=$quarter_cycles" [current_fileset]

    create_ip -name zynq_ultra_ps_e -vendor xilinx.com -library ip -module_name host_ps
    set_property -dict [list \
        CONFIG.PSU__USE__M_AXI_GP0 {0} CONFIG.PSU__USE__M_AXI_GP1 {0} CONFIG.PSU__USE__M_AXI_GP2 {0} \
        CONFIG.PSU__FPGA_PL0_ENABLE {1} \
        CONFIG.PSU__CRL_APB__PL0_REF_CTRL__SRCSEL {IOPLL} \
        CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ {100}] [get_ips host_ps]
    set actual_mhz [get_property CONFIG.PSU__CRL_APB__PL0_REF_CTRL__ACT_FREQMHZ [get_ips host_ps]]
    puts "PS_ACTUAL_CLOCK_MHZ=$actual_mhz"
    if {abs($actual_mhz - 100.0) > 0.01} {error "PS clock is not 100 MHz; inspect clock configuration"}

    create_ip -name vio -vendor xilinx.com -library ip -module_name host_vio
    set_property -dict [list \
        CONFIG.C_NUM_PROBE_IN {5} CONFIG.C_NUM_PROBE_OUT {5} \
        CONFIG.C_PROBE_IN0_WIDTH {1} CONFIG.C_PROBE_IN1_WIDTH {8} \
        CONFIG.C_PROBE_IN2_WIDTH {1} CONFIG.C_PROBE_IN3_WIDTH {1} CONFIG.C_PROBE_IN4_WIDTH {4} \
        CONFIG.C_PROBE_OUT0_WIDTH {32} CONFIG.C_PROBE_OUT1_WIDTH {1} \
        CONFIG.C_PROBE_OUT2_WIDTH {1} CONFIG.C_PROBE_OUT3_WIDTH {1} CONFIG.C_PROBE_OUT4_WIDTH {1} \
        CONFIG.C_PROBE_OUT0_INIT_VAL {0x00000000} CONFIG.C_PROBE_OUT1_INIT_VAL {0x0} \
        CONFIG.C_PROBE_OUT2_INIT_VAL {0x0} CONFIG.C_PROBE_OUT3_INIT_VAL {0x0} CONFIG.C_PROBE_OUT4_INIT_VAL {0x0}] [get_ips host_vio]
    generate_target all [get_ips]
    foreach ip [get_ips {host_ps host_vio}] {create_ip_run $ip}
    update_compile_order -fileset sources_1
    launch_runs synth_1 -jobs 2
    wait_on_run synth_1
    if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
        error "Synthesis failed: [get_property STATUS [get_runs synth_1]]"
    }
    launch_runs impl_1 -to_step route_design -jobs 2
    wait_on_run impl_1
    if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
        error "Implementation failed: [get_property STATUS [get_runs impl_1]]"
    }
    open_run impl_1
    write_checkpoint [file join $output_dir routed.dcp]
    config_timing_analysis -disable_flight_delays false -ignore_io_paths false
    config_timing_corners -corner Slow -delay_type min_max
    config_timing_corners -corner Fast -delay_type min_max
    set_delay_model -interconnect actual
    verify_bridge_clock_and_pg [file join $output_dir extra-verification.rpt]
    report_config_timing -file [file join $output_dir timer-settings.rpt]
    report_clocks -file [file join $output_dir clocks.rpt]
    report_io -file [file join $output_dir io.rpt]
    report_utilization -file [file join $output_dir utilization.rpt]
    report_drc -file [file join $output_dir drc.rpt]
    if {[llength [get_drc_violations -quiet -filter {SEVERITY == Error}]]} {
        error "DRC errors remain; see drc.rpt"
    }
    report_route_status -file [file join $output_dir route.rpt]
    report_timing_summary -delay_type min_max -report_unconstrained -file [file join $output_dir timing.rpt]
    report_bus_skew -file [file join $output_dir bus-skew.rpt]
    report_datasheet -show_all_corners -sort_by port -file [file join $output_dir datasheet.rpt]
    report_return_sampler
    write_ibis -force [file join $output_dir host.ibs]
    write_xdc -force [file join $output_dir implemented.xdc]

    set f [open [file join $input_dir expected-ports.tsv] r]
    gets $f header
    set checked 0
    while {[gets $f line] >= 0} {
        if {$line eq ""} {continue}
        lassign [split $line "\t"] name ball bank direction standard drive slew pullup
        set port [get_ports -quiet $name]
        if {[llength $port] != 1 || [get_property PACKAGE_PIN $port] ne $ball ||
            [get_property IOSTANDARD $port] ne $standard} {error "Pin mismatch: $name"}
        set expected_direction [expr {$direction eq "input" ? "IN" : "OUT"}]
        if {[get_property DIRECTION $port] ne $expected_direction} {error "Direction mismatch: $name"}
        if {$direction eq "output" && ([get_property DRIVE $port] != $drive ||
            [get_property SLEW $port] ne $slew)} {error "Drive/slew mismatch: $name"}
        incr checked
    }
    close $f
    if {$checked != 54 || [llength [get_ports]] != 54} {error "Expected all 54 board signals"}
    # Check the constant as well as the package pin before exporting the image.
    set buf [get_cells -of_objects [get_nets -of_objects [get_ports irq]] -filter {REF_NAME == OBUF}]
    if {[llength $buf] != 1} {error "Expected one IRQ output buffer, found $buf"}
    set wire_to_pad [get_nets -segments -of_objects [get_pins $buf/I]]
    set sources [get_pins -leaf -of_objects $wire_to_pad -filter {DIRECTION == OUT}]
    if {[llength $sources] != 1 || [get_property REF_NAME [get_cells -of_objects $sources]] ne "GND"} {
        error "AB14 must be hardwired low, found $sources"
    }
    set receipt [open [file join $output_dir irq-guard.tsv] w]
    puts $receipt "port\tball\tdrive\tslew\tconstant"
    puts $receipt "irq\tAB14\t4\tSLOW\t0"
    close $receipt
    puts "ALL_54_PINS_VERIFIED"
    status IMPLEMENTED_UNQUALIFIED_IO_TIMING
}
if {[catch {build} message options]} {
    status "FAILED: $message"
    puts stderr [dict get $options -errorinfo]
    exit 1
}
exit
