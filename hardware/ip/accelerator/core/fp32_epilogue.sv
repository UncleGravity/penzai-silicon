// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Compact bit-exact Profile-2 Rev 3 streaming epilogue helpers:
//   1. 2-stage pipelined FP32 activation unit:
//        act_mode == 2'd0: NONE (bypass)
//        act_mode == 2'd1: RELU (exact IEEE-754 max(+0.0, x))
//        act_mode == 2'd2: SILU (32-segment PWL sigmoid * x; <0.004 abs err on [-10,10])
//   2. Combinational K32 FP32 -> (FP16 Sx, INT8 q) requantizer:
//        16-bin upper-bound FP16 scale LUT + 8x11 reciprocal multiply (94-99% INT8 range)
// Bit-exact to model/fp32_matmul.py and penzai/runtime/drivers/cpu_ref.cpp.
module fp32_epilogue (
    input  wire        clk,
    input  wire        rst_n,

    // 2-stage activation pipeline (used during ACT_RUN, 1 lane/clk)
    input  wire        act_in_valid,
    input  wire [1:0]  act_mode,
    input  wire [3:0]  act_in_lane,
    input  wire [31:0] act_in_data,
    output wire        act_out_valid,
    output logic [3:0] act_out_lane,
    output logic [31:0] act_out_data,

    // Combinational K32 scale solver from block max |y| (31-bit FP32 magnitude)
    input  wire [30:0] rq_max_abs,
    output logic [15:0] rq_sx_f16,
    output logic        rq_is_zero,
    output logic [7:0]  rq_max_exp_eff,
    output logic [10:0] rq_recip_eff,

    // Combinational FP32 -> INT8 element quantizer using latched scale parameters
    input  wire [31:0] rq_y_in,
    input  wire        rq_cfg_zero,
    input  wire [7:0]  rq_cfg_max_exp,
    input  wire [10:0] rq_cfg_recip,
    output logic [7:0] rq_q8_out
);
    localparam logic [1:0] ACT_NONE = 2'd0,
                           ACT_RELU = 2'd1,
                           ACT_SILU = 2'd2;

    // ==================== 1. PIPELINED FP32 ACTIVATION (SiLU / ReLU) ====================
    function automatic logic [10:0] silu_base_lut(input logic [4:0] seg);
        case (seg)
            5'd0:  silu_base_lut = 11'd1024;
            5'd1:  silu_base_lut = 11'd1151;
            5'd2:  silu_base_lut = 11'd1275;
            5'd3:  silu_base_lut = 11'd1391;
            5'd4:  silu_base_lut = 11'd1497;
            5'd5:  silu_base_lut = 11'd1592;
            5'd6:  silu_base_lut = 11'd1674;
            5'd7:  silu_base_lut = 11'd1745;
            5'd8:  silu_base_lut = 11'd1804;
            5'd9:  silu_base_lut = 11'd1853;
            5'd10: silu_base_lut = 11'd1893;
            5'd11: silu_base_lut = 11'd1925;
            5'd12: silu_base_lut = 11'd1951;
            5'd13: silu_base_lut = 11'd1972;
            5'd14: silu_base_lut = 11'd1988;
            5'd15: silu_base_lut = 11'd2001;
            5'd16: silu_base_lut = 11'd2011;
            5'd17: silu_base_lut = 11'd2019;
            5'd18: silu_base_lut = 11'd2026;
            5'd19: silu_base_lut = 11'd2030;
            5'd20: silu_base_lut = 11'd2034;
            5'd21: silu_base_lut = 11'd2037;
            5'd22: silu_base_lut = 11'd2040;
            5'd23: silu_base_lut = 11'd2042;
            5'd24: silu_base_lut = 11'd2043;
            5'd25: silu_base_lut = 11'd2044;
            5'd26: silu_base_lut = 11'd2045;
            5'd27: silu_base_lut = 11'd2046;
            5'd28: silu_base_lut = 11'd2046;
            5'd29: silu_base_lut = 11'd2047;
            5'd30: silu_base_lut = 11'd2047;
            default: silu_base_lut = 11'd2047;
        endcase
    endfunction

    function automatic logic [6:0] silu_diff_lut(input logic [4:0] seg);
        case (seg)
            5'd0:  silu_diff_lut = 7'd127;
            5'd1:  silu_diff_lut = 7'd124;
            5'd2:  silu_diff_lut = 7'd116;
            5'd3:  silu_diff_lut = 7'd106;
            5'd4:  silu_diff_lut = 7'd95;
            5'd5:  silu_diff_lut = 7'd82;
            5'd6:  silu_diff_lut = 7'd71;
            5'd7:  silu_diff_lut = 7'd59;
            5'd8:  silu_diff_lut = 7'd49;
            5'd9:  silu_diff_lut = 7'd40;
            5'd10: silu_diff_lut = 7'd32;
            5'd11: silu_diff_lut = 7'd26;
            5'd12: silu_diff_lut = 7'd21;
            5'd13: silu_diff_lut = 7'd16;
            5'd14: silu_diff_lut = 7'd13;
            5'd15: silu_diff_lut = 7'd10;
            5'd16: silu_diff_lut = 7'd8;
            5'd17: silu_diff_lut = 7'd6;
            5'd18: silu_diff_lut = 7'd5;
            5'd19: silu_diff_lut = 7'd4;
            5'd20: silu_diff_lut = 7'd3;
            5'd21: silu_diff_lut = 7'd3;
            5'd22: silu_diff_lut = 7'd2;
            5'd23: silu_diff_lut = 7'd1;
            5'd24: silu_diff_lut = 7'd1;
            5'd25: silu_diff_lut = 7'd1;
            5'd26: silu_diff_lut = 7'd1;
            5'd27: silu_diff_lut = 7'd0;
            5'd28: silu_diff_lut = 7'd1;
            5'd29: silu_diff_lut = 7'd0;
            5'd30: silu_diff_lut = 7'd0;
            default: silu_diff_lut = 7'd0;
        endcase
    endfunction

    // Stage 0: LUT + linear interp + 16x12 unsigned product
    wire        ax_sx = act_in_data[31];
    wire [7:0]  ax_ex = act_in_data[30:23];
    wire [22:0] ax_mx = act_in_data[22:0];

    wire        silu_direct = (act_mode != ACT_SILU) || (ax_ex == 8'd0) || (ax_ex >= 8'd130);
    wire [31:0] direct_val  = (act_mode == ACT_NONE) ? act_in_data :
                              (act_mode == ACT_RELU) ? (ax_sx ? 32'd0 : act_in_data) :
                              (ax_ex == 8'd0 || ax_sx) ? 32'd0 : act_in_data;

    wire [7:0]  u_shift = 8'd129 - ax_ex;
    wire [9:0]  u10     = (ax_ex >= 8'd130 || u_shift >= 8'd10) ? 10'd0 : ({1'b1, ax_mx[22:14]} >> u_shift[3:0]);
    wire [4:0]  u_seg   = u10[9:5];
    wire [4:0]  u_frac  = u10[4:0];
    wire [10:0] s_base  = silu_base_lut(u_seg);
    wire [6:0]  s_diff  = silu_diff_lut(u_seg);
    wire [11:0] s_step  = {5'd0, s_diff} * {7'd0, u_frac};
    wire [11:0] sig_pos = {1'b0, s_base} + {5'd0, s_step[11:5]};
    wire [11:0] sig_val = ax_sx ? (12'd2048 - sig_pos) : sig_pos;
    wire [15:0] mant16  = {1'b1, ax_mx[22:8]};
    wire [27:0] silu_prod_full = {12'd0, mant16} * {16'd0, sig_val};

    logic [1:0]  act_v;
    logic [3:0]  s0_lane;
    logic        s0_direct, s0_sx;
    logic [7:0]  s0_ex;
    logic [31:0] s0_direct_val;
    logic [26:0] s0_prod;

    // Stage 1: Lead-one detect on s0_prod[26:16] (bit >= 15 guaranteed since mant16 >= 2^15, sig_val >= 1)
    function automatic logic [4:0] lead_one_27(input logic [26:16] v);
        begin
            if      (v[26]) lead_one_27 = 5'd26;
            else if (v[25]) lead_one_27 = 5'd25;
            else if (v[24]) lead_one_27 = 5'd24;
            else if (v[23]) lead_one_27 = 5'd23;
            else if (v[22]) lead_one_27 = 5'd22;
            else if (v[21]) lead_one_27 = 5'd21;
            else if (v[20]) lead_one_27 = 5'd20;
            else if (v[19]) lead_one_27 = 5'd19;
            else if (v[18]) lead_one_27 = 5'd18;
            else if (v[17]) lead_one_27 = 5'd17;
            else if (v[16]) lead_one_27 = 5'd16;
            else            lead_one_27 = 5'd15;
        end
    endfunction

    wire [4:0]  s1_lead = lead_one_27(s0_prod[26:16]);
    wire signed [9:0] s1_exp_signed = $signed({2'b00, s0_ex}) + $signed({5'd0, s1_lead}) - 10'sd26;
    wire [26:0] s1_norm = (s1_lead >= 5'd23)
        ? (s0_prod >> (s1_lead - 5'd23))
        : (s0_prod << (5'd23 - s1_lead));
    wire [31:0] s1_silu_val = (s1_exp_signed <= 10'sd0)
        ? {s0_sx, 31'd0}
        : {s0_sx, s1_exp_signed[7:0], s1_norm[22:0]};

    assign act_out_valid = rst_n && act_v[1];

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            act_v <= 2'd0;
        end else begin
            act_v <= {act_v[0], act_in_valid};
        end
    end

    always_ff @(posedge clk) begin
        if (act_in_valid) begin
            s0_lane       <= act_in_lane;
            s0_direct     <= silu_direct;
            s0_direct_val <= direct_val;
            s0_sx         <= ax_sx;
            s0_ex         <= ax_ex;
            s0_prod       <= silu_prod_full[26:0];
        end
        if (act_v[0]) begin
            act_out_lane <= s0_lane;
            act_out_data <= s0_direct ? s0_direct_val : s1_silu_val;
        end
    end

    // ==================== 2. K32 FP32 -> (FP16 Sx, INT8 q) REQUANTIZER ====================
    function automatic logic [9:0] rq_sx_mant_lut(input logic [3:0] b);
        case (b)
            4'd0:  rq_sx_mant_lut = 10'd73;
            4'd1:  rq_sx_mant_lut = 10'd138;
            4'd2:  rq_sx_mant_lut = 10'd202;
            4'd3:  rq_sx_mant_lut = 10'd267;
            4'd4:  rq_sx_mant_lut = 10'd331;
            4'd5:  rq_sx_mant_lut = 10'd396;
            4'd6:  rq_sx_mant_lut = 10'd460;
            4'd7:  rq_sx_mant_lut = 10'd525;
            4'd8:  rq_sx_mant_lut = 10'd589;
            4'd9:  rq_sx_mant_lut = 10'd654;
            4'd10: rq_sx_mant_lut = 10'd718;
            4'd11: rq_sx_mant_lut = 10'd783;
            4'd12: rq_sx_mant_lut = 10'd847;
            4'd13: rq_sx_mant_lut = 10'd912;
            4'd14: rq_sx_mant_lut = 10'd976;
            default: rq_sx_mant_lut = 10'd9;
        endcase
    endfunction

    function automatic logic [10:0] rq_recip_lut(input logic [3:0] b);
        case (b)
            4'd0:  rq_recip_lut = 11'd1911;
            4'd1:  rq_recip_lut = 11'd1804;
            4'd2:  rq_recip_lut = 11'd1710;
            4'd3:  rq_recip_lut = 11'd1624;
            4'd4:  rq_recip_lut = 11'd1547;
            4'd5:  rq_recip_lut = 11'd1476;
            4'd6:  rq_recip_lut = 11'd1413;
            4'd7:  rq_recip_lut = 11'd1353;
            4'd8:  rq_recip_lut = 11'd1300;
            4'd9:  rq_recip_lut = 11'd1249;
            4'd10: rq_recip_lut = 11'd1203;
            4'd11: rq_recip_lut = 11'd1160;
            4'd12: rq_recip_lut = 11'd1120;
            4'd13: rq_recip_lut = 11'd1083;
            4'd14: rq_recip_lut = 11'd1048;
            default: rq_recip_lut = 11'd1015;
        endcase
    endfunction

    wire [7:0] rq_max_exp = rq_max_abs[30:23];
    wire [3:0] rq_bin     = rq_max_abs[22:19];
    wire       rq_bump    = (rq_bin == 4'd15);
    wire signed [9:0] rq_sx_exp_s = $signed({2'b00, rq_max_exp}) - 10'sd119 + {9'd0, rq_bump};

    always_comb begin
        if (rq_max_exp == 8'd0 || rq_sx_exp_s <= 10'sd0) begin
            rq_is_zero     = 1'b1;
            rq_sx_f16      = 16'h0000;
            rq_max_exp_eff = 8'd0;
            rq_recip_eff   = 11'd0;
        end else if (rq_sx_exp_s >= 10'sd31) begin
            rq_is_zero     = 1'b0;
            rq_sx_f16      = 16'h7BFF;
            rq_max_exp_eff = 8'd149;
            rq_recip_eff   = 11'd1015;
        end else begin
            rq_is_zero     = 1'b0;
            rq_sx_f16      = {1'b0, rq_sx_exp_s[4:0], rq_sx_mant_lut(rq_bin)};
            rq_max_exp_eff = rq_max_exp;
            rq_recip_eff   = rq_recip_lut(rq_bin);
        end
    end

    // Element quantization: q = round(|y| / Sx), clamped to [-127, +127]
    wire        qy_sign = rq_y_in[31];
    wire [7:0]  qy_exp  = rq_y_in[30:23];
    wire [7:0]  qy_mant = {1'b1, rq_y_in[22:16]};
    wire [18:0] qy_prod = {11'd0, qy_mant} * {8'd0, rq_cfg_recip};
    wire [7:0]  qy_dexp = rq_cfg_max_exp - qy_exp;

    always_comb begin
        logic [6:0]  q_mag;
        logic [4:0]  sh;
        logic [19:0] prod_rnd;
        logic [19:0] q_shifted;
        q_mag     = 7'd0;
        sh        = 5'd11;
        prod_rnd  = 20'd0;
        q_shifted = 20'd0;

        if (rq_cfg_zero || qy_exp == 8'd0) begin
            q_mag = 7'd0;
        end else if (qy_exp > rq_cfg_max_exp) begin
            q_mag = 7'd127;
        end else if (qy_dexp >= 8'd8) begin
            q_mag = 7'd0;
        end else begin
            sh        = 5'd11 + {2'd0, qy_dexp[2:0]};
            prod_rnd  = {1'b0, qy_prod} + (20'd1 << (sh - 5'd1));
            q_shifted = prod_rnd >> sh;
            q_mag     = (q_shifted > 20'd127) ? 7'd127 : q_shifted[6:0];
        end

        if (q_mag == 7'd0)
            rq_q8_out = 8'd0;
        else if (qy_sign)
            rq_q8_out = 8'd0 - {1'b0, q_mag};
        else
            rq_q8_out = {1'b0, q_mag};
    end

    wire _unused_ep = &{1'b0, ax_mx[7:0], s_step[4:0], silu_prod_full[27],
                        s1_norm[26:23], rq_max_abs[18:0], rq_y_in[15:0]};
endmodule

`default_nettype wire
