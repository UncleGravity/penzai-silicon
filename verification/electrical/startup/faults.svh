// Reuse the actual Penzai DUT, AXI tasks and ideal MMCM model.
// In this sweep, PG is the asynchronous level at the FPGA input.
// All numbers in this file use the Penzai testbench's 1 ps timescale.
integer caught = 0, missed = 0, recoveries = 0;
time drop_at = 0;
time disable_at = 0;
time worst_delay = 0;
always @(negedge if_enable) disable_at = $time;

task automatic exercise(input integer kind, input integer phase_ps, input integer pulse_ps);
    integer arms;
    time expected_edge;
    reg expect_catch;
    begin
        if (kind == 0 || kind == 1) begin
            write('h04, 1);
            check_off();
            write('h04, 3);
            if (kind == 1) @(negedge link_clk);
        end else if (kind == 2) begin
            write('h04, 3);
            last_fall = 0;
            repeat (2) @(negedge aclk);
            if (reset_n || link_clk) $fatal(1, "Warm reset not held");
        end else if (kind == 3) begin
            @(posedge link_clk);
        end else begin
            @(negedge link_clk);
        end
        @(negedge aclk);
        #(phase_ps);
        if (if_enable !== 1'b1) $fatal(1, "Unexpected disarm");
        arms = enable_count;
        expected_edge = phase_ps < 5000 ? 5000-phase_ps : 15000-phase_ps;
        if (expected_edge == pulse_ps) $fatal(1, "Avoid digital sample race");
        expect_catch = pulse_ps > expected_edge;
        drop_at = $time;
        if_power_good_n = 1;
        #(pulse_ps);
        if_power_good_n = 0;
        repeat (55) @(negedge aclk);
        if (enable_count != arms) $fatal(1, "Unexpected automatic rearm");
        if (expect_catch) begin
            caught++;
            check_off();
            check_read('h08, 'hff, 'h80);
            if (disable_at < drop_at || disable_at-drop_at != expected_edge + 10000)
                $fatal(1, "PG revoke timing wrong at %0d %0d %0d", kind, phase_ps, pulse_ps);
            if (disable_at-drop_at > worst_delay) worst_delay = disable_at-drop_at;
            write('h04, 3);
            startup();
            recoveries++;
        end else begin
            missed++;
            if (!if_enable || !reset_n || !dut.link_active)
                $fatal(1, "Unexpected state after unsampled pulse");
        end
        $display("CASE %0d %0d %0d %0d %0d", kind, phase_ps, pulse_ps, expect_catch,
                 expect_catch ? disable_at-drop_at : 0);
    end
endtask

initial begin
    #2000000000;
    $fatal(1, "Fault matrix timeout");
end
initial begin
    repeat (5) @(negedge aclk);
    aresetn = 1;
    allow_lock = 1;
    if_power_good_n = 1;
    write('h04, 3);
    wait (dut.settled && dut.steps == 56);
    repeat (20) @(negedge aclk);
    check_off();
    if_power_good_n = 0;
    startup();
    for (integer kind = 0; kind < 5; kind++) begin
        for (integer phase_ps = 250; phase_ps < 10000; phase_ps += 1000) begin
            exercise(kind, phase_ps, 1000);
            exercise(kind, phase_ps, 5000);
            exercise(kind, phase_ps, 10100);
            exercise(kind, phase_ps, 40000);
        end
    end
    if (caught+missed != 200 || caught != recoveries) $fatal(1,"Incomplete campaign");
    $display("PASS %0d captured, %0d unsampled, %0d recoveries, max disable delay %0d ps",
             caught, missed, recoveries, worst_delay);
    $finish;
end
endmodule
