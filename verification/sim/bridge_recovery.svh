// SPDX-License-Identifier: Apache-2.0
// Inserted before TX/RX in the powered bridge vector loop. Routed control
// wires only trigger injection. All recovery traffic uses AXI and chip pins.
if (op == "PG" || op == "LL" || op == "SR") begin
    case (value)
        0: begin // Incomplete host write, actually reaching SRAM
            do @(posedge chip_clk); while ({
                package_dut.chip.\i_chip_core.matrix_fp32.scratchpad.banks[0].macro_enable ,
                package_dut.chip.\i_chip_core.matrix_fp32.scratchpad.banks[0].macro_write
            } !== 2'b11);
        end
        1: begin // Sustained MAC clock, past the single setup pulse
            wait (package_dut.chip.\i_chip_core.matrix_fp32.engine.run_mac === 1'b1);
            repeat (3) @(posedge chip_clk);
            if (package_dut.chip.\i_chip_core.matrix_fp32.engine.run_mac !== 1'b1)
                $fatal(1, "MAC injection missed compute");
        end
        2: wait (package_dut.chip.\i_chip_core.matrix_fp32.engine.scale.scaler.valid[0] === 1'b1);
        3: begin // Stop polling until the bridge and link both backpressure the chip
            wait (dut.u_bridge.rx_full === 1'b1);
            repeat (3) @(posedge chip_clk);
            if ({chip_valid,chip_rx_ready} !== 2'b10)
                $fatal(1, "Expected a stalled return");
        end
        default: $fatal(1, "Unknown fault stage");
    endcase
    if (op == "SR") begin
        write('h04, 3);
        // write() returns half a base cycle after acceptance. Keep the
        // previous reset level through the final falling clock at the die.
        if ({reset_n,link_clk} !== 2'b10) $fatal(1, "Missing warm reset guard");
        @(negedge aclk);
        if ({reset_n,link_clk} !== 2'b00) $fatal(1, "Warm reset did not stop low");
        last_fall = 0; // The low interval spans reset until the divider restarts.
    end else begin
        @(negedge aclk);
        if (op == "PG") if_power_good_n = 1;
        else allow_lock = 0;
        repeat (5) @(negedge aclk);
        check_off();
        if ({chip_reset_n,chip_ready,chip_valid,chip_irq,chip_data} !== 12'b0)
            $fatal(1, "Powered package did not drive idle levels during reset");
        if_power_good_n = 0;
        allow_lock = 1;
        repeat (15) @(negedge aclk);
        check_off();
        check_read('h08, 'hffffff, 'h80); // no automatic rearm, no stale bytes
        if (op == "LL") begin
            if (dut.fault !== 1'b1) $fatal(1, "Clock fault did not latch");
            aresetn = 0; // Rehome the MMCM under PS reset after loss of lock
            repeat (5) @(negedge aclk);
            aresetn = 1;
            wait (dut.settled && dut.steps == 56);
            repeat (15) @(negedge aclk);
            check_off();
            check_read('h08, 'hffffff, 'h80);
        end
        write('h04, 3);
    end
    startup(); // 4 clocks reset, 4 settling, 23/17 ns waveform
    check_read('h08, 'hffffff, 'h4000c9); // all 64 TX slots free, RX empty
    $display("REARM %s %0d", op, value);
    // Each rearm is followed by INFO, fresh operands and two checked results.
end else
