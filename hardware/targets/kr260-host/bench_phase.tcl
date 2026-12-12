# Bench-only overrides for the existing kr260.tcl implementation recipe.
# No false paths or asynchronous-clock groups hide the related sampler paths.

proc bench_sample_clock {} {
    set clocks [get_clocks -of_objects [get_pins sampling_clock/mmcm/CLKOUT0]]
    if {[llength $clocks] != 1 || [get_property PERIOD $clocks] != 10.0} {
        error "Expected one 100 MHz generated sample clock"
    }
    return $clocks
}

proc verify_bridge_clock_and_pg {report_path} {
    global output_dir
    set sample_clock [bench_sample_clock]
    set base 0
    set sample 0
    foreach pin [get_pins -hierarchical -filter {NAME =~ bridge/* && REF_PIN_NAME == C}] {
        set clocks [get_clocks -of_objects $pin]
        if {[llength $clocks] != 1 || [get_property PERIOD $clocks] != 10.0} {
            error "Invalid bridge clock: $pin"
        }
        if {[string match bridge/sampled_* $pin]} {
            if {$clocks ne $sample_clock} {error "Sampler is not on the MMCM clock: $pin"}
            incr sample
        } else {
            if {[get_property NAME $clocks] ne "clk_pl_0"} {error "Bridge launch/accounting clock changed: $pin"}
            incr base
        }
    }
    if {$sample != 10 || $base < 1} {error "Unexpected bridge clock inventory"}
    if {[get_property PULLTYPE [get_ports if_power_good_n]] ne "PULLUP"} {error "Missing power-good pullup"}
    set cell [get_cells sampling_clock/mmcm]
    if {[llength $cell] != 1 || [get_property REF_NAME $cell] ne "MMCME4_ADV"} {error "Wrong sample MMCM"}
    set f [open [file join $output_dir phase-config.tsv] w]
    puts $f "property\tvalue"
    puts $f "sample_clock\t[get_property NAME $sample_clock]"
    puts $f "base_registers\t$base"
    puts $f "sample_registers\t$sample"
    foreach property {CLKIN1_PERIOD DIVCLK_DIVIDE CLKFBOUT_MULT_F CLKOUT0_DIVIDE_F CLKOUT0_PHASE CLKOUT0_DUTY_CYCLE CLKOUT0_USE_FINE_PS CLKFBOUT_USE_FINE_PS CLKOUT1_USE_FINE_PS CLKOUT2_USE_FINE_PS CLKOUT3_USE_FINE_PS CLKOUT4_USE_FINE_PS CLKOUT5_USE_FINE_PS CLKOUT6_USE_FINE_PS} {
        puts $f "$property\t[get_property $property $cell]"
    }
    close $f
    set f [open $report_path w]
    puts $f "PASS: $base bridge registers use clk_pl_0; 10 samplers use [get_property NAME $sample_clock]; both 10 ns; if_power_good_n PULLTYPE=PULLUP"
    close $f
}

proc report_return_sampler {} {
    global output_dir
    set samplers [get_cells -hierarchical -filter {NAME =~ bridge/sampled_* && REF_NAME =~ FD*}]
    if {[llength $samplers] != 10} {error "Expected ten return sampler registers"}
    set f [open [file join $output_dir sampler-cells.tsv] w]
    puts $f "name\tref_name\tclock_pin\tclock_net\tis_c_inverted"
    foreach cell [lsort $samplers] {
        set pin [get_pins -of_objects $cell -filter {REF_PIN_NAME == C}]
        set inverted [get_property IS_C_INVERTED $cell]
        if {$inverted ni {1 true 1'b1}} {error "Return sampler must use falling edges"}
        puts $f "$cell\t[get_property REF_NAME $cell]\t$pin\t[get_nets -of_objects $pin]\t$inverted"
    }
    close $f
    set outputs [get_pins -of_objects $samplers -filter {REF_PIN_NAME == Q}]
    set inputs [get_pins -of_objects $samplers -filter {DIRECTION == IN && REF_PIN_NAME != C}]
    set base_registers [all_registers -clock [get_clocks clk_pl_0]]
    set sample_clock [bench_sample_clock]
    set f [open [file join $output_dir phase-timing.tsv] w]
    puts $f "phase\tshift_ns\tkind\tdelay\textra_uncertainty_ns\tslack_ns\tpath_count"
    set base_clock [get_clocks clk_pl_0]
    # Keep the native generated-clock waveform, inherited latency, routed clock
    # path and automatic jitter. Extra inter-clock uncertainty conservatively
    # reserves only the adverse effect of each fixed phase setting; favorable
    # effects receive no credit. Do not replace generated-clock source latency.
    # Native and zero-extra-uncertainty reports must match exactly. Restoring
    # nominal last leaves no phase-analysis penalty on bitstream generation.
    foreach {phase shift} {native 0.0 early -2.0 late 2.0 nominal 0.0} {
        if {$phase ne "native"} {
            foreach from [list $base_clock $sample_clock] {
                if {$from eq $base_clock} {set to $sample_clock} else {set to $base_clock}
                set_clock_uncertainty -setup 0.0 -from $from -to $to
                set_clock_uncertainty -hold 0.0 -from $from -to $to
            }
            if {$phase eq "early"} {
                set_clock_uncertainty -setup 2.0 -from $base_clock -to $sample_clock
                set_clock_uncertainty -hold 2.0 -from $sample_clock -to $base_clock
            } elseif {$phase eq "late"} {
                set_clock_uncertainty -setup 2.0 -from $sample_clock -to $base_clock
                set_clock_uncertainty -hold 2.0 -from $base_clock -to $sample_clock
            }
        }
        foreach kind {internal controls} {
            if {$kind eq "internal"} {
                set from $outputs; set to $base_registers
            } else {
                set from $base_registers; set to $inputs
            }
            foreach delay {max min} {
                set paths [get_timing_paths -from $from -to $to -delay_type $delay -max_paths 100 -nworst 2 -quiet]
                if {![llength $paths]} {error "Missing sampler $phase/$kind/$delay paths"}
                set worst 1e9
                foreach path $paths {set worst [expr {min($worst, [get_property SLACK $path])}]}
                set extra 0.0
                if {($phase eq "early" && (($kind eq "controls" && $delay eq "max") || ($kind eq "internal" && $delay eq "min"))) ||
                    ($phase eq "late" && (($kind eq "internal" && $delay eq "max") || ($kind eq "controls" && $delay eq "min")))} {
                    set extra 2.0
                }
                puts $f "$phase\t$shift\t$kind\t$delay\t$extra\t$worst\t[llength $paths]"
                report_timing -from $from -to $to -delay_type $delay -max_paths 100 -nworst 2 -path_type full_clock_expanded -file [file join $output_dir phase-$phase-$kind-$delay.rpt]
                if {$phase eq "nominal"} {
                    file copy -force [file join $output_dir phase-$phase-$kind-$delay.rpt] [file join $output_dir sampler-$kind-$delay.rpt]
                }
                if {$worst < 0} {error "Sampler $phase/$kind/$delay timing failed: $worst"}
            }
        }
        report_timing_summary -delay_type min_max -report_unconstrained -file [file join $output_dir phase-$phase-summary.rpt]
    }
    close $f
    set f [open [file join $output_dir ps-clock-config.tsv] w]
    puts $f "property\tvalue"
    foreach property [lsort [list_property [get_ips host_ps]]] {
        if {[string match *PL0_REF_CTRL* $property] || [string match *IOPLL* $property]} {
            puts $f "$property\t[get_property $property [get_ips host_ps]]"
        }
    }
    close $f
    puts BENCH_PHASE_EXTREMES_VERIFIED
}
