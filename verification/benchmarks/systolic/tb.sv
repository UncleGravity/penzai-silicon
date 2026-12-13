// SPDX-License-Identifier: Apache-2.0
// Score complete signed products independently of the hardware recoding.
`timescale 1ns/1ps
module tb #(parameter integer LANES = 1, METHOD = 0);
    reg clk = 0, clear = 0, valid = 0;
    reg [1:0] fmt;
    reg [2:0] step;
    reg signed [7:0] x;
    reg [8*LANES-1:0] weights;
    wire [21*LANES-1:0] sums;
    wire last;
    integer expected [0:LANES-1];

`ifdef MAPPED
    shohin_pe dut (.*);
`else
    shohin_pe #(.LANES(LANES), .METHOD(METHOD)) dut (.*);
`endif

    // Count only physical accumulator bits. METHOD 3 sign-extends a 14-bit sum.
    localparam [21*LANES-1:0] MASK = {LANES{(METHOD == 3) ? 21'h03fff : 21'h1fffff}};
    reg [21*LANES-1:0] previous = 0;
    wire [21*LANES-1:0] changed = (previous ^ sums) & MASK;
    wire [21*LANES-1:0] ones = sums & MASK;
    integer toggles = 0, high_bits = 0;
    reg count_activity = 0;

    task automatic tick;
        #17 clk = 1;
        #23 clk = 0;
        if (count_activity) begin
            toggles = toggles + $countones(changed);
            high_bits = high_bits + $countones(ones);
            previous = sums;
        end
    endtask

    task automatic check;
        for (int i = 0; i < LANES; i++)
            if ($signed(sums[i*21 +: 21]) !== expected[i])
                $fatal(1, "method=%0d fmt=%0d lane=%0d x=%0d w=%h got=%0d want=%0d",
                       METHOD, fmt, i, x, weights[i*8 +: 8],
                       $signed(sums[i*21 +: 21]), expected[i]);
    endtask

    task automatic restart;
        clear = 1;
        valid = 1; // Clear wins even during an unfinished product.
        tick();
        clear = 0;
        for (int i = 0; i < LANES; i++) expected[i] = 0;
        check();
    endtask

    task automatic product(input integer value, input bit stalls);
        integer count, w;
        reg [21*LANES-1:0] held;
        x = value;
        count = (fmt == 0 || x == 0) ? 1 :
                (fmt == 1) ? (METHOD == 1 ? 4 : 2) : (METHOD == 0 || METHOD == 4 ? 4 : 8);
        if (METHOD == 5 && fmt == 1 && value != 0) begin
            count = 3;
            for (int i = 0; i < LANES; i++)
                if (weights[i*8 +: 4] == 8) count = 4;
        end
        for (int s = 0; s < count; s++) begin
            step = s;
            if (stalls && ($urandom % 4 == 0)) begin
                held = sums;
                valid = 0;
                tick();
                if (sums !== held) $fatal(1, "accumulators changed during stall");
            end
            valid = 1;
            tick();
            if (last !== (s == count - 1)) $fatal(1, "bad last step");
        end
        for (int i = 0; i < LANES; i++) begin
            if (fmt == 1) w = $signed(weights[i*8 +: 4]);
            else w = $signed(weights[i*8 +: 8]);
            expected[i] = expected[i] + value * w;
        end
        check();
    endtask

    // Each trace line is one input and one unpacked lane vector.
    task automatic replay(input string path, input string trace);
        integer fd, n, status;
        reg [1:0] f;
        reg [7:0] a;
        reg [8*LANES-1:0] w;
        fd = $fopen(path, "r");
        if (fd == 0) $fatal(1, "missing input");
        n = 0;
        fmt = 0;
        x = 0;
        step = 0;
        weights = 0;
        restart();
        count_activity = 1;
        $dumpfile(trace);
        $dumpvars(0, tb.dut);
        status = $fscanf(fd, "%h %h %h", f, a, w);
        while (status == 3) begin
            if (n % 32 == 0) begin
                restart();
                fmt = f;
            end
            if (fmt != f || (METHOD == 3 && f != 0)) $fatal(1, "bad format");
            weights = w;
            product($signed(a), 0);
            n = n + 1;
            status = $fscanf(fd, "%h %h %h", f, a, w);
        end
        if (!$feof(fd) || status > 0 || n == 0 || n % 32 != 0) $fatal(1, "bad stimulus");
        $fclose(fd);
        $display("PASS products=%0d cycles=%0d toggles=%0d ones=%0d final=%0d", n, $time/40-1, toggles, high_bits, $countones(ones));
    endtask

    string path, trace;
    integer lo, hi;
    initial begin
        if ($value$plusargs("stimulus=%s", path)) begin
            if (!$value$plusargs("vcd=%s", trace)) $fatal(1, "missing trace path");
            replay(path, trace);
            $finish;
        end
        x = -128;
        step = 0;
        if (METHOD == 3) begin
            fmt = 0;
            weights = {LANES{8'hff}};
            restart();
            repeat (32) product(-128, 0); // +4096 requires 14 signed bits.
        end else begin
            weights = {LANES{8'h80}};
            fmt = 2;
            restart();
            repeat (32) product(-128, 0); // +524288 requires 21 signed bits.
            restart();
            weights = {LANES{8'h07}};
            product(-53, 0);
            step = 0;
            tick();
            step = 1;
            restart();
        end

        for (int f = 0; f < (METHOD == 3 ? 1 : 3); f++) begin
            fmt = f;
            lo = f == 0 ? -1 : f == 1 ? -8 : -128;
            hi = f == 0 ?  1 : f == 1 ?  7 :  127;
            if ($test$plusargs("exhaustive")) begin
                if (LANES != 1) $fatal(1, "use LANES=1 for +exhaustive");
                for (int a = -128; a <= 127; a++)
                    for (int b = lo; b <= hi; b++) begin
                        weights = b;
                        restart();
                        product(a, 0);
                    end
            end
            repeat (8) begin
                restart();
                for (int k = 0; k < 32; k++) begin
                    for (int i = 0; i < LANES; i++)
                        weights[i*8 +: 8] = k == 0 ? lo : k == 1 ? hi :
                                            f == 0 ? ($urandom % 3) - 1 : $urandom;
                    product(k == 0 ? 127 : k == 1 ? -128 : k == 2 ? 0 :
                            $signed($urandom % 256) - 128, 1);
                end
            end
        end
        $display("PASS method=%0d lanes=%0d exhaustive=%0d", METHOD, LANES,
                 $test$plusargs("exhaustive"));
        $finish;
    end
endmodule
