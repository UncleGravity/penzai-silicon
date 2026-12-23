// SPDX-License-Identifier: Apache-2.0
// View only the two combinational functions, independent of the activation pipeline.
module rq_scale(input wire [30:0] peak, input wire [31:0] y, input wire [19:0] cfg, output wire [35:0] scale);
  fp32_epilogue dut (
    .clk(1'b0), .rst_n(1'b0), .act_in_valid(1'b0), .act_mode(2'b0), .act_in_lane(4'b0), .act_in_data(32'b0),
    .rq_max_abs(peak), .rq_sx_f16(scale[35:20]), .rq_is_zero(scale[19]),
    .rq_max_exp_eff(scale[18:11]), .rq_recip_eff(scale[10:0]),
    .rq_y_in(y), .rq_cfg_zero(cfg[19]), .rq_cfg_max_exp(cfg[18:11]), .rq_cfg_recip(cfg[10:0])
  );
endmodule

// Compare every FP32 bit pattern and every scale configuration to an integer
// reference. Round half up by retaining one guard bit before adding one.
module rq_byte(input wire [30:0] peak, input wire [31:0] y, input wire zero, input wire [7:0] max_exp,
               input wire [10:0] recip, output wire mismatch);
  wire [7:0] q;
  fp32_epilogue dut (
    .clk(1'b0), .rst_n(1'b0), .act_in_valid(1'b0), .act_mode(2'b0), .act_in_lane(4'b0), .act_in_data(32'b0),
    .rq_max_abs(peak),
    .rq_y_in(y), .rq_cfg_zero(zero), .rq_cfg_max_exp(max_exp), .rq_cfg_recip(recip), .rq_q8_out(q)
  );

  wire [7:0] exp = y[30:23];
  wire [7:0] mant = {1'b1, y[22:16]};
  wire [18:0] product = mant * recip;
  wire [8:0] delta = {1'b0, max_exp} - {1'b0, exp};
  wire [18:0] rounded = ((product >> (10 + delta)) + 1) >> 1;
  wire [7:0] mag = zero || exp == 0 ? 0 :
                   exp > max_exp ? 127 :
                   delta >= 8 ? 0 :
                   rounded > 127 ? 127 : rounded[7:0];
  assign mismatch = q != (y[31] ? -mag : mag);
endmodule
