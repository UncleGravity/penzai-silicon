// SPDX-License-Identifier: Apache-2.0
// K32 integer dot study after unpacking. A row shares x, fmt and step.
// METHOD 0 Booth, 1 bit serial, 2 canonical INT4 + serial INT8,
// 3 ternary-only lower bound, 4 canonical INT4 + Booth INT8,
// 5 signed magnitude INT4 + serial INT8.
// fmt 0 decoded ternary, 1 low signed nibble, 2 signed byte.
// The external sequencer holds inputs across all slices of one product.
`default_nettype none
module shohin_pe #(
    parameter integer LANES = 1,
    parameter integer METHOD = 0
) (
    input wire clk, clear, valid,
    input wire [1:0] fmt,
    input wire [2:0] step,
    input wire [7:0] x,
    input wire [8*LANES-1:0] weights,
    output wire last,
    output wire [21*LANES-1:0] sums
);
    localparam integer WIDTH = (METHOD == 3) ? 14 : 21;
    wire ternary = (METHOD == 3) || fmt == 0;
    wire serial = METHOD == 1 || METHOD == 5 || (METHOD == 2 && fmt == 2);
    wire [LANES-1:0] minimum;
    wire [2:0] int4_last = (METHOD == 1) ? 3'd3 :
                           (METHOD == 5) ? ((|minimum) ? 3'd3 : 3'd2) : 3'd1;
    wire [2:0] int8_last = (METHOD == 0 || METHOD == 4) ? 3'd3 : 3'd7;
    assign last = ternary || x == 0 || step == (fmt == 1 ? int4_last : int8_last);
    wire [2:0] shift = ternary ? 3'd0 : serial ? step : {step[1:0], 1'b0};
    wire signed [15:0] pos = $signed({{8{x[7]}}, x}) <<< shift;
    wire signed [15:0] neg = -pos;
    wire signed [15:0] twice = pos <<< 1;
    wire signed [15:0] neg_twice = neg <<< 1;
    wire take = valid && x != 0;

    for (genvar i = 0; i < LANES; i = i+1) begin : lane
        wire [7:0] w = weights[8*i +: 8];
        // Only -8 needs a fourth magnitude bit. Keep the whole row in step.
        assign minimum[i] = w[3:0] == 4'h8;
        wire [3:0] magnitude = w[3] ? -w[3:0] : w[3:0];
        wire sign_mag = METHOD == 5 && fmt == 1;
        // Radix-4 digit = -2*hi + mid + carry. For canonical INT4,
        // change the carry for +2 and -6 to avoid adjacent nonzero bits.
        wire [8:0] extended = {w, 1'b0};
        wire [2:0] window = extended[{1'b0, step[1:0], 1'b0} +: 3];
        wire canonical = (METHOD == 2 || METHOD == 4) && fmt == 1;
        wire c = w[1] && (w[2] || w[0]);
        wire hi = canonical && !step[0] ? c : window[2];
        wire mid = window[1];
        wire lo = canonical && step[0] ? c : window[0];
        // Changing the low digit from -2 to +2 preserves nonzero and magnitude.
        wire nz = ternary ? w[0] : sign_mag ? magnitude[step[1:0]] : serial ? w[step] :
                  (canonical && !step[0]) ? |w[1:0] : (hi != mid || mid != lo);
        wire negative = ternary ? w[1] : sign_mag ? w[3] :
                        serial ? (step == (fmt == 1 ? 3 : 7)) : hi;
        wire two = !ternary && !serial &&
                   ((canonical && !step[0]) ? (w[1] && !w[0]) : (hi != mid && mid == lo));
        wire signed [15:0] term = negative ? (two ? neg_twice : neg) : (two ? twice : pos);
        wire signed [20:0] extended_term = {{5{term[15]}},term};
        wire signed [WIDTH-1:0] addend = extended_term[WIDTH-1:0];
        reg signed [WIDTH-1:0] acc;
        always @(posedge clk) begin
            if (clear) acc <= 0;
            else if (take && nz) acc <= acc + addend;
        end
        assign sums[i*21 +: 21] = {{(21-WIDTH){acc[WIDTH-1]}}, acc};
    end
endmodule
`default_nettype wire
