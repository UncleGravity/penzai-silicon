# Paired-launch duty-clock audit. Native generated clocks, uncertainty and flight delays remain enabled.
proc duty_output_cells {} {
    set cells [get_cells {bridge/link_clock_early_reg bridge/link_clock_late_reg}]
    if {[llength $cells] != 2} {error "Expected two launch registers: $cells"}
    foreach cell $cells {
        if {![string match FD* [get_property REF_NAME $cell]]} {error "Unexpected launch primitive: $cell"}
    }
    return $cells
}

proc report_duty_clock_edges {} {
    global output_dir
    foreach corner {Slow Fast} {
        set other [expr {$corner eq "Slow" ? "Fast" : "Slow"}]
        config_timing_corners -corner $corner -delay_type min_max
        config_timing_corners -corner $other -delay_type none
        foreach delay {max min} {
            foreach edge {rise fall} {
                foreach branch {early late} {
                    set source [get_pins bridge/link_clock_${branch}_reg/Q]
                    report_timing -from $source -${edge}_to [get_ports link_clk] -delay_type $delay -max_paths 1 -nworst 1 -path_type full_clock_expanded -input_pins -file [file join $output_dir clock-${corner}-${delay}-${edge}-${branch}.rpt]
                }
            }
        }
    }
    config_timing_corners -corner Slow -delay_type min_max
    config_timing_corners -corner Fast -delay_type min_max
}

proc related_clock {pin} {
    set clocks [get_clocks -of_objects [get_pins $pin]]
    if {[llength $clocks] != 1 || [get_property PERIOD $clocks] != 10.0} {error "Expected one100MHz clock at $pin"}
    return $clocks
}

proc verify_bridge_clock_and_pg {report_path} {
    global output_dir
    set sample [related_clock sampling_clock/mmcm/CLKOUT0]
    set launch [related_clock sampling_clock/mmcm/CLKOUT1]
    set late_launch [related_clock sampling_clock/mmcm/CLKOUT2]
    if {$sample eq $launch || $sample eq $late_launch || $launch eq $late_launch || $sample eq "clk_pl_0" || $launch eq "clk_pl_0" || $late_launch eq "clk_pl_0"} {error "Related clocks unexpectedly alias"}
    set f [open [file join $output_dir bridge-clocks.tsv] w]
    puts $f "cell\tclock\tperiod\twaveform\tinverted"
    set counts [dict create base 0 sample 0 launch 0]
    foreach cell [get_cells -hierarchical -filter {NAME =~ bridge/* && REF_NAME =~ FD*}] {
        set pins [get_pins -of_objects $cell -filter {REF_PIN_NAME == C}]
        set clocks [get_clocks -of_objects $pins]
        if {[llength $clocks] != 1 || [get_property PERIOD $clocks] != 10.0} {error "Invalid register clock: $cell"}
        set inverse [get_property IS_C_INVERTED $cell]
        if {[string match bridge/sampled_* $cell]} {
            if {$clocks ne $sample || $inverse ni {1 true 1'b1}} {error "Wrong sample clock/edge: $cell"}
            dict incr counts sample
        } elseif {$cell in {bridge/link_clock_early_reg bridge/link_clock_late_reg}} {
            set expected [expr {$cell eq "bridge/link_clock_early_reg" ? $launch : $late_launch}]
            if {$clocks ne $expected || $inverse ni {0 false 1'b0 {}}} {error "Wrong launch clock/edge: $cell"}
            dict incr counts launch
        } else {
            if {[get_property NAME $clocks] ne "clk_pl_0"} {error "Unexpected clock on $cell"}
            dict incr counts base
            if {$cell in {bridge/predicted_link_clk_reg bridge/launch_reset_n_reg} && $inverse ni {1 true 1'b1}} {error "Prediction/reset preparation must use base falling edge"}
        }
        puts $f "$cell\t$clocks\t[get_property PERIOD $clocks]\t[get_property WAVEFORM $clocks]\t$inverse"
    }
    close $f
    set output_cells [duty_output_cells]
    set early_q [get_pins bridge/link_clock_early_reg/Q]
    set late_q [get_pins bridge/link_clock_late_reg/Q]
    set early_net [get_nets -of_objects $early_q]
    set late_net [get_nets -of_objects $late_q]
    set early_lut [get_cells -of_objects [get_pins -leaf -of_objects $early_net -filter {DIRECTION == IN}] -filter {REF_NAME == LUT2}]
    set late_lut [get_cells -of_objects [get_pins -leaf -of_objects $late_net -filter {DIRECTION == IN}] -filter {REF_NAME == LUT2}]
    if {[llength $early_lut] != 1 || $early_lut ne $late_lut || [get_property INIT $early_lut] ne "4'hE"} {error "Paired launch output is not one monotonic OR LUT2: $early_lut / $late_lut"}
    set f [open [file join $output_dir launch-topology.tsv] w]
    puts $f "early_source\tlate_source\tor_cell\tinit"
    puts $f "$early_q\t$late_q\t$early_lut\t[get_property INIT $early_lut]"
    close $f
    if {[dict get $counts sample] != 10 || [dict get $counts launch] != 2 || [dict get $counts base] < 2} {error "Wrong clocked register inventory"}
    foreach cell {bridge/predicted_link_clk_reg bridge/launch_reset_n_reg} {
        if {[llength [get_cells -quiet $cell]] != 1} {error "Missing prepared clock/reset register: $cell"}
    }
    if {[get_property PULLTYPE [get_ports if_power_good_n]] ne "PULLUP"} {error "Missing power-good pullup"}
    set f [open [file join $output_dir phase-config.tsv] w]
    puts $f "property\tvalue"
    puts $f "sample_clock\t$sample"
    puts $f "launch_clock\t$launch"
    puts $f "late_launch_clock\t$late_launch"
    puts $f "sample_waveform\t[get_property WAVEFORM $sample]"
    puts $f "launch_waveform\t[get_property WAVEFORM $launch]"
    puts $f "late_launch_waveform\t[get_property WAVEFORM $late_launch]"
    foreach key {base sample launch} {puts $f "${key}_registers\t[dict get $counts $key]"}
    set cell [get_cells sampling_clock/mmcm]
    if {[get_property REF_NAME $cell] ne "MMCME4_ADV"} {error "Unexpected clock primitive"}
    foreach property {CLKIN1_PERIOD DIVCLK_DIVIDE CLKFBOUT_MULT_F CLKOUT0_DIVIDE_F CLKOUT0_PHASE CLKOUT0_DUTY_CYCLE CLKOUT0_USE_FINE_PS CLKOUT1_DIVIDE CLKOUT1_PHASE CLKOUT1_DUTY_CYCLE CLKOUT1_USE_FINE_PS CLKOUT2_DIVIDE CLKOUT2_PHASE CLKOUT2_DUTY_CYCLE CLKFBOUT_USE_FINE_PS CLKOUT2_USE_FINE_PS CLKOUT3_USE_FINE_PS CLKOUT4_USE_FINE_PS CLKOUT5_USE_FINE_PS CLKOUT6_USE_FINE_PS} {
        puts $f "$property\t[get_property $property $cell]"
    }
    puts $f "output_cells\t$output_cells"
    close $f
    foreach clock [list $launch $late_launch] {
        set wave [get_property WAVEFORM $clock]
        if {[llength $wave] != 2 || abs([lindex $wave 0]) > .001 || abs([lindex $wave 1]-5.) > .001} {error "Realized launch waveform is not5/5ns: $wave"}
    }
    foreach {key expected} {CLKOUT1_PHASE 36.0 CLKOUT1_DUTY_CYCLE .5 CLKOUT2_PHASE 144.0 CLKOUT2_DUTY_CYCLE .5} {
        if {abs([get_property $key $cell]-$expected) > .0001} {error "Wrong MMCM parameter $key"}
    }
    set f [open $report_path w]
    puts $f "PASS: delayed clock inventory verified; base [dict get $counts base]; sample10; launch2; power-good pullup"
    close $f
}

proc report_return_sampler {} {
    global output_dir
    set sample [related_clock sampling_clock/mmcm/CLKOUT0]
    set launch [related_clock sampling_clock/mmcm/CLKOUT1]
    set late_launch [related_clock sampling_clock/mmcm/CLKOUT2]
    set base [get_clocks clk_pl_0]
    set samplers [get_cells -hierarchical -filter {NAME =~ bridge/sampled_* && REF_NAME =~ FD*}]
    set f [open [file join $output_dir sampler-cells.tsv] w]
    puts $f "name\tref_name\tclock_pin\tclock_net\tis_c_inverted"
    foreach cell [lsort $samplers] {
        set pin [get_pins -of_objects $cell -filter {REF_PIN_NAME == C}]
        puts $f "$cell\t[get_property REF_NAME $cell]\t$pin\t[get_nets -of_objects $pin]\t[get_property IS_C_INVERTED $cell]"
    }
    close $f
    set outputs [get_pins -of_objects $samplers -filter {REF_PIN_NAME == Q}]
    set inputs [get_pins -of_objects $samplers -filter {DIRECTION == IN && REF_PIN_NAME != C}]
    set base_registers [all_registers -clock $base]
    set f [open [file join $output_dir phase-timing.tsv] w]
    puts $f "phase\tshift_ns\tkind\tdelay\textra_uncertainty_ns\tslack_ns\tpath_count"
    foreach {phase shift} {native 0.0 early 0.5 nominal 1.5 late 2.5 zero 0.0} {
        if {$phase ne "native"} {
            foreach from [list $base $sample] {
                if {$from eq $base} {set to $sample} else {set to $base}
                set_clock_uncertainty -setup 0.0 -from $from -to $to
                set_clock_uncertainty -hold 0.0 -from $from -to $to
            }
            if {$shift > 0} {
                set_clock_uncertainty -setup $shift -from $sample -to $base
                set_clock_uncertainty -hold $shift -from $base -to $sample
            }
        }
        foreach kind {internal controls} {
            if {$kind eq "internal"} {set from $outputs; set to $base_registers} else {set from $base_registers; set to $inputs}
            foreach delay {max min} {
                set paths [get_timing_paths -from $from -to $to -delay_type $delay -max_paths 100 -nworst 2 -quiet]
                if {![llength $paths]} {error "Missing sampler paths $phase/$kind/$delay"}
                set worst 1e9
                foreach path $paths {set worst [expr {min($worst, [get_property SLACK $path])}]}
                set extra 0.0
                if {($kind eq "internal" && $delay eq "max") || ($kind eq "controls" && $delay eq "min")} {set extra $shift}
                puts $f "$phase\t$shift\t$kind\t$delay\t$extra\t$worst\t[llength $paths]"
                report_timing -from $from -to $to -delay_type $delay -max_paths 100 -nworst 2 -path_type full_clock_expanded -file [file join $output_dir phase-$phase-$kind-$delay.rpt]
                if {$phase eq "nominal"} {file copy -force [file join $output_dir phase-$phase-$kind-$delay.rpt] [file join $output_dir sampler-$kind-$delay.rpt]}
                if {$worst < 0} {error "Sampler timing fails at $phase/$kind/$delay: $worst"}
            }
        }
        report_timing_summary -delay_type min_max -report_unconstrained -file [file join $output_dir phase-$phase-summary.rpt]
    }
    close $f
    set predictors [get_cells {bridge/predicted_link_clk_reg bridge/launch_reset_n_reg}]
    set prepared_q [get_pins -of_objects $predictors -filter {REF_PIN_NAME == Q}]
    set launch_register [duty_output_cells]
    set launch_inputs [get_pins -of_objects $launch_register -filter {DIRECTION == IN && REF_PIN_NAME != C && REF_PIN_NAME != CLK && REF_PIN_NAME != CLKDIV}]
    set prediction_inputs [get_pins -of_objects $predictors -filter {DIRECTION == IN && REF_PIN_NAME != C}]
    set f [open [file join $output_dir launch-timing.tsv] w]
    puts $f "kind\tdelay\tslack_ns\tpath_count"
    foreach kind {prediction launch} {
        if {$kind eq "prediction"} {set from $base_registers;set to $prediction_inputs} else {set from $prepared_q;set to $launch_inputs}
        foreach delay {max min} {
            set paths [get_timing_paths -from $from -to $to -delay_type $delay -max_paths 100 -nworst 4 -quiet]
            if {![llength $paths]} {error "Missing prepared launch path $kind/$delay"}
            set worst 1e9
            foreach path $paths {set worst [expr {min($worst, [get_property SLACK $path])}]}
            puts $f "$kind\t$delay\t$worst\t[llength $paths]"
            report_timing -from $from -to $to -delay_type $delay -max_paths 100 -nworst 4 -path_type full_clock_expanded -file [file join $output_dir launch-$kind-$delay.rpt]
            if {$worst < 0} {error "Prepared launch timing fails $kind/$delay: $worst"}
        }
    }
    close $f
    report_clock_interaction -file [file join $output_dir clock-interaction.rpt]
    report_exceptions -file [file join $output_dir exceptions.rpt]
    set f [open [file join $output_dir ps-clock-config.tsv] w]
    puts $f "property\tvalue"
    foreach property [lsort [list_property [get_ips host_ps]]] {
        if {[string match *PL0_REF_CTRL* $property] || [string match *IOPLL* $property]} {puts $f "$property\t[get_property $property [get_ips host_ps]]"}
    }
    close $f
    report_duty_clock_edges
    puts DUTY_CLOCK_PHASE_AND_LAUNCH_TIMING_VERIFIED
}
