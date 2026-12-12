// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Compact deterministic FP32 K32 block scaler & truncating accumulator (Profile 2 Rev 2).
// Bit-exact to model/fp32_matmul.py and penzai/fpga/rtl/lib/fadd.v (MANT_W=23).
// Supports all 5 weight precisions (Q1_0 through Q8_0; dot in [-524288, +524288]).
//
// 7-stage stallable pipeline (II=1, zero transparent latches, payload-free reset):
//   S0: Decompose FP16 Sx/Sw + 11x11 scale multiply + fault detect
//   S1: 22x20 unsigned dot-magnitude multiply -> 41-bit mag_prod
//   S2: Leading-one detect on 41-bit mag_prod + normalize -> term_f32 (exp in [79,177])
//   S3: fadd decode + select larger exponent
//   S4: fadd right-shift align smaller mantissa (truncating)
//   S5: fadd magnitude compare + 25-bit add/sub + leading-one detect & normalize ctrl
//   S6: fadd barrel-shift + assemble / saturate / flush-zero -> out_acc
module fp32_block_scaler (
    input  wire               clk,
    input  wire               payload_clk,
    input  wire               rst_n,
    input  wire               in_valid,
    output wire               in_ready,
    input  wire [3:0]         in_lane,
    input  wire signed [20:0] in_dot,
    input  wire [15:0]        in_sx,
    input  wire [15:0]        in_sw,
    input  wire [31:0]        in_acc,
    output wire               out_valid,
    input  wire               out_ready,
    output logic [3:0]        out_lane,
    output logic [31:0]       out_acc,
    output logic              out_fault
);
    logic [6:0] valid;
    wire advance = !valid[6] || out_ready;
    assign in_ready  = rst_n && advance;
    assign out_valid = rst_n && valid[6];

    // ==================== S0: FP16 DECOMPOSE & 11x11 SCALE MUL ====================
    wire        sx_sub  = (in_sx[14:10] == 5'd0);
    wire        sw_sub  = (in_sw[14:10] == 5'd0);
    wire        in_flt  = (in_sx[14:10] == 5'h1f) || (in_sw[14:10] == 5'h1f) ||
                          (in_acc[30:23] == 8'hff);
    wire [10:0] mant_x  = sx_sub ? {1'b0, in_sx[9:0]} : {1'b1, in_sx[9:0]};
    wire [10:0] mant_w  = sw_sub ? {1'b0, in_sw[9:0]} : {1'b1, in_sw[9:0]};
    wire signed [6:0] exp_x = sx_sub ? -7'sd24 : ($signed({2'b00, in_sx[14:10]}) - 7'sd25);
    wire signed [6:0] exp_w = sw_sub ? -7'sd24 : ($signed({2'b00, in_sw[14:10]}) - 7'sd25);
    wire        dot_neg = in_dot[20];
    wire [20:0] dot_abs_full = dot_neg ? (-in_dot) : in_dot;
    wire [19:0] dot_abs = dot_abs_full[19:0]; // 0..524288 (0x80000)

    logic [3:0]  lane_s0;
    logic        fault_s0, sign_s0;
    logic signed [7:0] exp_sum_s0; // [-48, +10]
    logic [21:0] scale_prod_s0;
    logic [19:0] dot_abs_s0;
    logic [31:0] acc_s0;

    // ==================== S1: 22x20 UNSIGNED PRODUCT (41 BITS) ====================
    // max(scale_prod_s0 * dot_abs_s0) = 2047^2 * 524288 = 2,196,876,689,408 < 2^41
    wire [41:0] mag_prod_full = {20'd0, scale_prod_s0} * {22'd0, dot_abs_s0};

    logic [3:0]  lane_s1;
    logic        fault_s1, sign_s1;
    logic signed [7:0] exp_sum_s1;
    logic [40:0] mag_prod_s1;
    logic [31:0] acc_s1;

    // ==================== S2: NORMALIZE 41-BIT PROD -> term_f32 ====================
    function automatic [5:0] lead_one_41(input [40:0] v);
        logic [40:0] f, oh;
        integer j;
        begin
            f = v | (v >> 1);
            f = f | (f >> 2);
            f = f | (f >> 4);
            f = f | (f >> 8);
            f = f | (f >> 16);
            f = f | (f >> 32);
            oh = f & ~(f >> 1);
            lead_one_41 = 6'd0;
            for (j = 0; j < 41; j = j + 1)
                if (oh[j]) lead_one_41 = lead_one_41 | j[5:0];
        end
    endfunction

    wire [5:0]  lead41 = lead_one_41(mag_prod_s1);
    wire signed [8:0] exp_t_calc = 9'sd127 + $signed({exp_sum_s1[7], exp_sum_s1}) +
                                   $signed({3'b000, lead41});
    wire [40:0] sig41_norm = (lead41 >= 6'd23)
        ? (mag_prod_s1 >> (lead41 - 6'd23))
        : (mag_prod_s1 << (6'd23 - lead41));
    wire [31:0] term_f32_comb = (mag_prod_s1 == 41'd0)
        ? 32'd0
        : {sign_s1, exp_t_calc[7:0], sig41_norm[22:0]};

    logic [3:0]  lane_s2;
    logic        fault_s2;
    logic [31:0] acc_s2, term_s2;

    // ==================== S3: FADD DECODE & EXPONENT COMPARE ====================
    wire        sa = acc_s2[31],  sb = term_s2[31];
    wire [7:0]  ea = acc_s2[30:23], eb = term_s2[30:23];
    wire [22:0] ma = acc_s2[22:0],  mb = term_s2[22:0];
    wire        a_ge_b = (ea >= eb);

    logic [3:0]  lane_s3;
    logic        fault_s3, a_zero_s3, b_zero_s3;
    logic [31:0] a_s3, b_s3;
    logic [7:0]  exp_big_s3, exp_diff_s3;
    logic [23:0] mant_big_s3, mant_small_s3;
    logic        sign_big_s3, sign_small_s3;

    // ==================== S4: FADD ALIGN SMALLER MANTISSA ====================
    wire [23:0] mant_small_aligned_s3 = (exp_diff_s3 > 8'd24)
        ? 24'd0
        : (mant_small_s3 >> exp_diff_s3[4:0]);

    logic [3:0]  lane_s4;
    logic        fault_s4, a_zero_s4, b_zero_s4;
    logic [31:0] a_s4, b_s4;
    logic [7:0]  exp_big_s4;
    logic [23:0] mant_big_s4, mant_small_aligned_s4;
    logic        sign_big_s4, sign_small_s4;

    // ==================== S5: FADD ADD/SUB + LEAD-ONE + NORM CTRL ====================
    wire        small_bigger_s4 = (mant_small_aligned_s4 > mant_big_s4);
    wire [23:0] m1_s4 = small_bigger_s4 ? mant_small_aligned_s4 : mant_big_s4;
    wire [23:0] m2_s4 = small_bigger_s4 ? mant_big_s4 : mant_small_aligned_s4;
    wire        res_sign_s4 = small_bigger_s4 ? sign_small_s4 : sign_big_s4;
    wire        same_sign_s4 = (sign_big_s4 == sign_small_s4);
    wire [24:0] mant_sum_s4 = same_sign_s4
        ? ({1'b0, m1_s4} + {1'b0, m2_s4})
        : ({1'b0, m1_s4} - {1'b0, m2_s4});

    function automatic [4:0] lead_one_25(input [24:0] v);
        logic [24:0] f, oh;
        integer j;
        begin
            f = v | (v >> 1);
            f = f | (f >> 2);
            f = f | (f >> 4);
            f = f | (f >> 8);
            f = f | (f >> 16);
            oh = f & ~(f >> 1);
            lead_one_25 = 5'd0;
            for (j = 0; j < 25; j = j + 1)
                if (oh[j]) lead_one_25 = lead_one_25 | j[4:0];
        end
    endfunction

    wire [4:0]  lead25_s4 = lead_one_25(mant_sum_s4);
    wire        sum_zero_s4 = (mant_sum_s4 == 25'd0);
    wire        shift_right_s4 = (lead25_s4 > 5'd23);
    wire [4:0]  right_amt_s4 = shift_right_s4 ? (lead25_s4 - 5'd23) : 5'd0;
    wire [4:0]  left_amt_s4  = (lead25_s4 < 5'd23) ? (5'd23 - lead25_s4) : 5'd0;
    wire signed [9:0] exp_signed_s4 = shift_right_s4
        ? ($signed({2'b00, exp_big_s4}) + $signed({5'd0, right_amt_s4}))
        : ($signed({2'b00, exp_big_s4}) - $signed({5'd0, left_amt_s4}));
    wire        underflow_s4 = sum_zero_s4 || (exp_signed_s4 <= 10'sd0);
    wire        overflow_s4  = (exp_signed_s4 >= 10'sd255);

    logic [3:0]  lane_s5;
    logic        fault_s5, a_zero_s5, b_zero_s5, res_sign_s5;
    logic [31:0] a_s5, b_s5;
    logic [24:0] mant_sum_s5;
    logic        shift_right_s5, underflow_s5, overflow_s5;
    logic [4:0]  right_amt_s5, left_amt_s5;
    logic [7:0]  exp_out_s5;

    // ==================== S6: FADD BARREL SHIFT & ASSEMBLE ====================
    wire [24:0] mant_norm_s5 = shift_right_s5
        ? (mant_sum_s5 >> right_amt_s5)
        : (mant_sum_s5 << left_amt_s5);
    wire [31:0] fadd_out_s5 = (a_zero_s5 && b_zero_s5) ? 32'd0
        : a_zero_s5    ? b_s5
        : b_zero_s5    ? a_s5
        : underflow_s5 ? {res_sign_s5, 31'd0}
        : overflow_s5  ? {res_sign_s5, 8'hfe, 23'h7fffff}
                       : {res_sign_s5, exp_out_s5, mant_norm_s5[22:0]};

    wire _unused_scaler = &{1'b0, dot_abs_full[20], mag_prod_full[41], exp_t_calc[8],
                            sig41_norm[40:23], mant_norm_s5[24:23]};

    // Only these seven bits need reset. Keep them on the link clock even
    // when the engine has stopped the clock to the empty payload pipeline.
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            valid <= 7'd0;
        end else if (advance) begin
            valid <= {valid[5:0], in_valid};
        end
    end

    // Payload pipeline registers (reset-free, gated by stage valid & advance)
    always_ff @(posedge payload_clk) begin
        if (advance) begin
            if (in_valid) begin
                lane_s0       <= in_lane;
                fault_s0      <= in_flt;
                sign_s0       <= in_sx[15] ^ in_sw[15] ^ dot_neg;
                exp_sum_s0    <= $signed({exp_x[6], exp_x}) + $signed({exp_w[6], exp_w});
                scale_prod_s0 <= mant_x * mant_w;
                dot_abs_s0    <= dot_abs;
                acc_s0        <= in_acc;
            end
            if (valid[0]) begin
                lane_s1     <= lane_s0;
                fault_s1    <= fault_s0;
                sign_s1     <= sign_s0;
                exp_sum_s1  <= exp_sum_s0;
                mag_prod_s1 <= mag_prod_full[40:0];
                acc_s1      <= acc_s0;
            end
            if (valid[1]) begin
                lane_s2  <= lane_s1;
                fault_s2 <= fault_s1;
                acc_s2   <= acc_s1;
                term_s2  <= term_f32_comb;
            end
            if (valid[2]) begin
                lane_s3       <= lane_s2;
                fault_s3      <= fault_s2;
                a_s3          <= acc_s2;
                b_s3          <= term_s2;
                a_zero_s3     <= (ea == 8'd0);
                b_zero_s3     <= (eb == 8'd0);
                exp_big_s3    <= a_ge_b ? ea : eb;
                exp_diff_s3   <= a_ge_b ? (ea - eb) : (eb - ea);
                mant_big_s3   <= a_ge_b ? {1'b1, ma} : {1'b1, mb};
                mant_small_s3 <= a_ge_b ? {1'b1, mb} : {1'b1, ma};
                sign_big_s3   <= a_ge_b ? sa : sb;
                sign_small_s3 <= a_ge_b ? sb : sa;
            end
            if (valid[3]) begin
                lane_s4               <= lane_s3;
                fault_s4              <= fault_s3;
                a_s4                  <= a_s3;
                b_s4                  <= b_s3;
                a_zero_s4             <= a_zero_s3;
                b_zero_s4             <= b_zero_s3;
                exp_big_s4            <= exp_big_s3;
                mant_big_s4           <= mant_big_s3;
                mant_small_aligned_s4 <= mant_small_aligned_s3;
                sign_big_s4           <= sign_big_s3;
                sign_small_s4         <= sign_small_s3;
            end
            if (valid[4]) begin
                lane_s5        <= lane_s4;
                fault_s5       <= fault_s4;
                a_s5           <= a_s4;
                b_s5           <= b_s4;
                a_zero_s5      <= a_zero_s4;
                b_zero_s5      <= b_zero_s4;
                res_sign_s5    <= res_sign_s4;
                mant_sum_s5    <= mant_sum_s4;
                shift_right_s5 <= shift_right_s4;
                right_amt_s5   <= right_amt_s4;
                left_amt_s5    <= left_amt_s4;
                exp_out_s5     <= exp_signed_s4[7:0];
                underflow_s5   <= underflow_s4;
                overflow_s5    <= overflow_s4;
            end
            if (valid[5]) begin
                out_lane  <= lane_s5;
                out_fault <= fault_s5;
                out_acc   <= fault_s5 ? 32'd0 : fadd_out_s5;
            end
        end
    end
endmodule

`default_nettype wire
