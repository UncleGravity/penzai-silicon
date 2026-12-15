// SPDX-License-Identifier: Apache-2.0
// Compare both phase-clock variants cycle by cycle, including the first job
// after aborting each possible engine state with the four-clock bridge reset.
`timescale 1ns/1ps
`default_nettype none
module phase_reset_tb;
    logic clk = 0, rst_n = 0, job_valid = 0;
    logic [255:0] job_descriptor = 0;
    logic [3:0] mem_ready = 0, mem_rsp_valid = 0;
    wire [3:0] valid[0:1], wr[0:1];
    wire [39:0] addr[0:1];
    wire [127:0] wdata[0:1];
    wire [15:0] strb[0:1];
    wire [7:0] status[0:1];
    wire done[0:1], ready[0:1];
    wire [31:0] total[0:1], compute[0:1], waiting[0:1];
    wire [127:0] mem_rdata = {32'h3f800000, 32'h3c003c00, 32'h7fff0040, 32'h55aa11f1};
    wire done_ready = 1'b0;  // Hold RESULT until reset.

    // Link waveform and a fixed-response mock SRAM with random stalls.
    always begin #17 clk = 1; #23 clk = 0; end
    logic [3:0] request = 0, access = 0;
    always @(posedge clk) begin
        request <= rst_n ? mem_ready & valid[0] : 4'd0;
        access <= rst_n ? request : 4'd0;
        mem_rsp_valid <= rst_n ? access : 4'd0;
    end
    // Grant only one requested bank. Stalls and arbitration are independent
    // of the gated copy so incorrect requests cannot change the stimulus.
    always @(negedge clk) begin
        int offset;
        offset = $urandom_range(3);
        mem_ready = 0;
        if ($urandom_range(3) != 0)
            for (int n=0; n<4; n++)
                if (valid[0][(offset+n)%4]) mem_ready = 4'b1 << ((offset+n)%4);
    end

`define ENGINE(NAME, INST, I) NAME INST ( \
        .clk, .rst_n, .job_valid, .job_descriptor, .job_ready(ready[I]), \
        .done_ready, .done_valid(done[I]), .done_status(status[I]), \
        .mem_valid(valid[I]), .mem_ready, .mem_write(wr[I]), .mem_addr(addr[I]), \
        .mem_wdata(wdata[I]), .mem_wstrb(strb[I]), .mem_rsp_valid, .mem_rdata, \
        .cycles_total(total[I]), .cycles_compute(compute[I]), .cycles_wait(waiting[I]))
    `ENGINE(fp32_matmul_engine_ref, reference, 0);
    `ENGINE(fp32_matmul_engine, gated, 1);
`undef ENGINE

    integer comparisons = 0;
    logic [12:0] suppressed = 0, active = 0;
    wire [12:0] gated_clocks = {gated.clk_mac, gated.clk_meta, gated.clk_fp,
                                gated.clk_pair, gated.clk_snapshot, gated.scale.clk_acc};
    always @(posedge clk) if (rst_n) begin
        // The valid bits advance on the link clock. The payload clock must
        // accompany every input and stay on until the last result drains.
        if ((gated.scale.fire || |gated.scale.scaler.valid) && gated.run_fp !== 1)
            $fatal(1, "Scaler payload clock stopped with live data");
        #1;
        if ({reference.clk_mac, reference.clk_meta, reference.clk_fp, reference.clk_pair,
             reference.clk_snapshot, reference.scale.clk_acc} !== 13'h1fff)
            $fatal(1, "Reference clocks must run continuously");
        suppressed = suppressed | ~gated_clocks;
        active = active | gated_clocks;
    end

    always @(negedge clk) if (rst_n) begin
        if ({reference.state, ready[0], done[0], status[0], valid[0], wr[0], addr[0],
             wdata[0], strb[0], total[0], compute[0], waiting[0]} !==
            {gated.state, ready[1], done[1], status[1], valid[1], wr[1], addr[1],
             wdata[1], strb[1], total[1], compute[1], waiting[1]})
            $fatal(1, "Divergence at %t in states %d/%d", $time, reference.state, gated.state);
        comparisons = comparisons + 1;
    end

    task automatic restart;
        begin
            rst_n = 0;
            job_valid = 0;
            repeat (4) @(posedge clk);
            #1;
            if (gated.state !== 0 || gated.scale.scaler.valid !== 0 ||
                gated.scale_busy !== 0 || gated.pending !== 0 ||
                gated.array.unpacker.emitting !== 0 || gated.array.unpacker.hold_full !== 0)
                $fatal(1, "Gated pipeline did not reset");
            if (gated.clk_fp !== 0)
                $fatal(1, "FP payload clock still toggling in reset");
            rst_n = 1;
            @(negedge clk); #1;
        end
    endtask

    task automatic launch;
        begin
            if (ready[0] !== 1 || ready[1] !== 1) $fatal(1, "Not ready after reset");
            // A stale descriptor must fail even after two otherwise identical jobs.
            job_descriptor[39:32] = job_descriptor[39:32] == 2 ? 1 : 2;
            job_valid = 1;
            @(posedge clk); #1;
            if (gated.desc !== job_descriptor) $fatal(1, "Missed first descriptor");
            job_valid = 0;
        end
    endtask

    initial begin
        // Accumulate, activate and requantize to exercise all 15 states.
        job_descriptor[7:0] = 4;
        job_descriptor[11:9] = 4;   // Q8
        job_descriptor[13:12] = 2;  // K32 scales
        job_descriptor[16:15] = 2;  // SiLU
        job_descriptor[17] = 1;     // Requantize
        job_descriptor[39:32] = 2;
        job_descriptor[47:40] = 32;
        job_descriptor[63:48] = 32;
        restart();
        for (integer target = 0; target < 15; target++) begin
            for (integer late = 0; late < 2; late++) begin
                if (target != 0) launch();
                else begin @(posedge clk); #1; end
                while (reference.state !== target) begin @(posedge clk); #1; end
                // Assert reset either before or after the gate-enable sample.
                if (late) begin @(negedge clk); #2; end
                restart();
                launch();
                while (done[0] !== 1) begin @(posedge clk); #1; end
                if (status[0] !== 1 || status[1] !== 1) $fatal(1, "Recovery job failed");
                restart();
            end
        end
        // Paired, two-block command exercises the second row and all eight
        // accumulator groups. Fused activation above takes the single-row path.
        job_descriptor[16:15] = 0;
        job_descriptor[17] = 0;
        job_descriptor[39:32] = 1;  // launch switches this to two
        job_descriptor[63:48] = 64;
        launch();
        while (done[0] !== 1) begin @(posedge clk); #1; end
        if (status[0] !== 1 || status[1] !== 1) $fatal(1, "Paired job failed");
        if (suppressed !== 13'h1fff || active !== 13'h1fff)
            $fatal(1, "Missing gate coverage active=%b suppressed=%b", active, suppressed);
        $display("PASS: 15 reset states x 2 phases, 13 gates exercised, %0d non-reset edges matched", comparisons);
        $finish;
    end

    initial begin #10000000; $fatal(1, "Timeout in state %d", reference.state); end
endmodule
`default_nettype wire
