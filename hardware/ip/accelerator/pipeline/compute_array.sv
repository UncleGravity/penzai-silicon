// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// One unpacker supplies a shared Booth digit to two rows of sixteen.
// Only the last slice consumes an activation. A complete word lasts four K.
module compute_array (
    input wire clk, clk_mac, clk_pair, rst_n, clear, run, paired,
    input wire [2:0] d_wformat,
    input wire word_valid, pair_valid,
    input wire [31:0] word_data, x_word_a, x_word_b,
    output wire word_ready, pair_ready,
    output wire mac_fire, complete,
    output wire [335:0] dots_a, dots_b
);
    logic signed [20:0] dot_acc [0:15], dot_other [0:15];
    logic [1:0]  x_byte_sel;

    logic [4:0]  mac_k;
    wire [7:0] x_a = x_word_a[8*x_byte_sel +: 8];
    wire [7:0] x_b = x_word_b[8*x_byte_sel +: 8];
    // Skip high Booth slices only when neither row needs them.
    wire x_zero = !(|x_a) && (!paired || !(|x_b));
    wire        unpack_clear = clear;
    wire        unpack_w_valid = run && word_valid;
    wire        unpack_w_ready;
    wire        unpack_row_valid;
    wire [15:0] unpack_w_nz, unpack_w_neg, unpack_w_two;
    wire [1:0]  unpack_w_shift;
    wire        unpack_last_slice;

    assign mac_fire = run && pair_valid && unpack_row_valid;
    assign word_ready = run && unpack_w_ready;
    assign pair_ready = run && unpack_row_valid && unpack_last_slice && x_byte_sel == 3;
    assign complete = mac_fire && unpack_last_slice && mac_k == 31;
    always_ff @(posedge clk) begin
        if (clear) begin
            x_byte_sel <= 0;
            mac_k <= 0;
        end else if (mac_fire && unpack_last_slice) begin
            x_byte_sel <= x_byte_sel + 2'd1;
            mac_k <= mac_k + 5'd1;
        end
    end
    for (genvar i = 0; i < 16; i++) begin : results
        assign dots_a[i*21+:21] = dot_acc[i];
        assign dots_b[i*21+:21] = dot_other[i];
    end

    fp32_weight_unpack unpacker (
        .clk(clk_mac), .rst_n(rst_n), .clear(unpack_clear), .wformat(d_wformat),
        .skip_slices(x_zero),
        .word_valid(unpack_w_valid), .word_ready(unpack_w_ready), .word_data(word_data),
        .row_valid(unpack_row_valid), .row_ready(mac_fire),
        .w_nz(unpack_w_nz), .w_neg(unpack_w_neg), .w_two(unpack_w_two),
        .w_shift(unpack_w_shift), .w_last_slice(unpack_last_slice)
    );

    function automatic signed [14:0] shifted(input [7:0] x, input [1:0] shift);
        shifted = $signed({{7{x[7]}}, x}) <<< {shift, 1'b0};
    endfunction
    wire signed [14:0] a_base = shifted(x_a, unpack_w_shift);
    wire signed [14:0] b_base = shifted(x_b, unpack_w_shift);

    function automatic signed [20:0] accumulate(
        input signed [20:0] prior,
        input signed [14:0] base,
        input signed [15:0] minus,
        input logic twice,
        input logic negate
    );
        logic signed [15:0] term;
        case ({twice, negate})
            2'b00: term = {base[14], base};
            2'b01: term = minus;
            2'b10: term = {base, 1'b0};
            default: term = {minus[14:0], 1'b0};
        endcase
        accumulate = prior + {{5{term[15]}}, term};
    endfunction

    wire signed [15:0] a_minus = -{a_base[14], a_base};
    wire signed [15:0] b_minus = -{b_base[14], b_base};

    always_ff @(posedge clk_mac) begin
        for (integer l = 0; l < 16; l = l + 1) begin
            if (clear)
                dot_acc[l] <= 21'sd0;
            else if (mac_fire && (|x_a) && unpack_w_nz[l])
                dot_acc[l] <= accumulate(dot_acc[l], a_base, a_minus,
                                         unpack_w_two[l], unpack_w_neg[l]);
        end
    end

    always_ff @(posedge clk_pair) begin
        for (integer l = 0; l < 16; l = l + 1) begin
            if (clear && paired)
                dot_other[l] <= 21'sd0;
            else if (mac_fire && paired && (|x_b) && unpack_w_nz[l])
                dot_other[l] <= accumulate(dot_other[l], b_base, b_minus,
                                           unpack_w_two[l], unpack_w_neg[l]);
        end
    end
endmodule

`default_nettype wire
