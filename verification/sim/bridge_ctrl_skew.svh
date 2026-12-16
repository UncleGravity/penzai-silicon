// SPDX-License-Identifier: Apache-2.0
// Exercise skewed AXI address/data, response stalls, and CTRL writes during
// early startup. All clock widths are measured on the external link pin.
    integer accepted = 0, responses = 0, max_wait = 0, pulses = 0;
    time rising = 0;
    always @(posedge link_clk) rising = $time;
    always @(negedge link_clk) if (rising != 0) begin
        if ($time - rising != HIGH_PS) $fatal(1,"Bad width %0d", $time - rising);
        pulses = pulses + 1;
    end
    always @(posedge aclk) if (aresetn) begin
        if (awready != wready) $fatal(1,"Split acceptance");
        if (awready) begin
            if (!(wr || (aw && w))) $fatal(1,"Accepted incomplete request");
            if (bvalid && !bready) $fatal(1,"Accepted before response");
            accepted = accepted + 1;
        end
        if (bvalid && bready) responses = responses + 1;
    end
    task automatic skewwrite(input integer data, gap, stall, input bit first_aw);
        integer wait_cycles;
        @(negedge aclk);
        addr = 'h04; wr_data = data;
        aw = first_aw; w = !first_aw;
        repeat (gap) begin
            @(posedge aclk);
            if (awready || wready) $fatal(1,"Accepted only one channel");
            @(negedge aclk);
        end
        aw = 1; w = 1;
        repeat (stall) begin
            @(posedge aclk);
            if (bready || !bvalid || bresp || awready || wready) $fatal(1,"Backpressure lost");
            @(negedge aclk);
        end
        bready = 1;
        wait_cycles = 0;
        @(posedge aclk);
        while (!awready || !wready) begin
            wait_cycles = wait_cycles + 1;
            if (wait_cycles > MAX_WAIT || !dut.link_rst_n) $fatal(1,"Stuck CTRL");
            @(posedge aclk);
        end
        if (wait_cycles > max_wait) max_wait = wait_cycles;
        @(negedge aclk);
        aw = 0; w = 0;
        if ({bvalid,bresp} !== 3'b100) $fatal(1,"Bad ACK");
    endtask
    initial begin #500000000; $fatal(1,"Timeout"); end
    initial begin
        repeat (5) @(negedge aclk);
        aresetn = 1;
        repeat (30) @(negedge aclk);
        check_off();
        skewwrite(0,4,0,0);
        skewwrite(3,5,0,1);
        repeat (20) @(negedge aclk);
        check_off();
        allow_lock = 1;
        startup();
        for (int cycles=0; cycles<EARLY_CYCLES; cycles++) begin
            write('h04, 3);
            wait (dut.link_rst_n === 1);
            repeat (cycles) @(posedge aclk);
            skewwrite(3,0,0,1);
            startup();
        end
        for (int edgecount=1; edgecount<=8; edgecount++) begin
            for (int phase=0; phase<PHASES; phase++) begin
                write('h04, 3);
                repeat (edgecount) @(posedge link_clk);
                repeat (phase) @(posedge aclk);
                skewwrite(3,0,0,1);
                startup();
            end
        end
        for (int dir=0; dir<=1; dir++) begin
            for (int gap=0; gap<=5; gap++) begin
                for (int stall=0; stall<=5; stall++) begin
                    bready = 0;
                    write('h04, 2);
                    skewwrite(0,gap,stall,dir);
                    check_off();
                    skewwrite(3,gap,0,!dir);
                    startup();
                end
            end
        end
        repeat (4) @(negedge aclk);
        // Two initial writes, pairs of reset writes and 72 three-write stall trials.
        if (accepted != 2 + 2*(EARLY_CYCLES + 8*PHASES) + 72*3 || accepted != responses) $fatal(1,"Lost response");
        $display("PASS %0d accepts, %0d responses, %0d pulses, %0d maximum added cycles",accepted,responses,pulses,max_wait);
        $finish;
    end
endmodule
