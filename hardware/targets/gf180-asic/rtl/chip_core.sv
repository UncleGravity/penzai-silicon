// SPDX-FileCopyrightText: © 2025 XXX Authors
// SPDX-License-Identifier: Apache-2.0

`default_nettype none

module chip_core #(
    parameter NUM_INPUT_PADS,
    parameter NUM_BIDIR_PADS,
    parameter NUM_ANALOG_PADS
) (
`ifdef USE_POWER_PINS
    inout  wire VDD,
    inout  wire VSS,
`endif
    input  wire clk,
    input  wire rst_n,

    input  wire [NUM_INPUT_PADS-1:0] input_in,
    output wire [NUM_INPUT_PADS-1:0] input_pu,
    output wire [NUM_INPUT_PADS-1:0] input_pd,

    input  wire [NUM_BIDIR_PADS-1:0] bidir_in,
    output wire [NUM_BIDIR_PADS-1:0] bidir_out,
    output wire [NUM_BIDIR_PADS-1:0] bidir_oe,
    output wire [NUM_BIDIR_PADS-1:0] bidir_cs,
    output wire [NUM_BIDIR_PADS-1:0] bidir_sl,
    output wire [NUM_BIDIR_PADS-1:0] bidir_ie,
    output wire [NUM_BIDIR_PADS-1:0] bidir_pu,
    output wire [NUM_BIDIR_PADS-1:0] bidir_pd,

    inout  wire [NUM_ANALOG_PADS-1:0] analog
);
    // The board contract uses the 1x0p5 slot: 46 bidirectional and 4 input pads.
    generate
        if (NUM_BIDIR_PADS != 46 || NUM_INPUT_PADS != 4) begin : invalid_pad_map
            initial $fatal(1, "The accelerator requires the 1x0p5 pad map");
        end
    endgenerate

    wire core_rst_n;
    wire h2c_ready;
    wire [7:0] c2h_data;
    wire c2h_valid, irq;

    // Profile-2 Rev 3: 16 native Radix-4 Booth lanes, unified FP32 block scaler,
    // 4 KiB burst V3 controller, and formally proved 1-bank/clk ping-pong arbiter.
    fp32_matmul_endpoint matrix_fp32 (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VSS(VSS),
`endif
        .clk(clk), .rst_n(rst_n), .core_rst_n(core_rst_n),
        .h2c_data(bidir_in[31:0]), .h2c_valid(input_in[0]), .h2c_ready(h2c_ready),
        .c2h_data(c2h_data), .c2h_valid(c2h_valid), .c2h_ready(input_in[1]), .irq(irq)
    );

    assign input_pu = '0;
    assign input_pd = '0;
    assign bidir_cs = '0;
    assign bidir_sl = '0;
    assign bidir_pu = '0;
    assign bidir_pd = '0;

    // Four pairs switch in order (1,2), (7,3), (0,4), (6,5) within one beat.
    // Keep VALID, READY and IRQ on the original paths.
    wire [7:0] return_byte;
`ifdef ASIC_RETURN_STAGGER
    for (genvar i = 0; i < 8; i++) begin : return_bit
        localparam integer STAGES = (i == 1 || i == 2) ? 0 :
                                    (i == 7 || i == 3) ? 1 :
                                    (i == 0 || i == 4) ? 6 : 7;
        if (STAGES != 0) begin : delayed
            wire [STAGES:0] chain;
            assign chain[0] = c2h_data[i];
            for (genvar j = 0; j < STAGES; j++) begin : stage
                (* keep *) gf180mcu_as_sc_mcu7t3v3__dlybuff_4 return_delay_cell (
`ifdef USE_POWER_PINS
                    .VDD(VDD), .VSS(VSS), .VNW(VDD), .VPW(VSS),
`endif
                    .A(chain[j]), .Y(chain[j+1])
                );
            end
            assign return_byte[i] = chain[STAGES];
        end else begin : direct
            assign return_byte[i] = c2h_data[i];
        end
    end
`else
    assign return_byte = c2h_data;
`endif

    // Fixed directions match hardware/boards/motherboard/design/wiring.json.
    assign bidir_out = {2'b00, irq, 1'b0, c2h_valid, h2c_ready, return_byte, 32'b0};
    // The byte has dedicated wires up to the external mux, just like VALID.
    // Keep driving the controller's reset-masked zero through clock stops.
    // The motherboard provides host isolation. Never tie package returns together.
    assign bidir_oe  = {2'b00, 1'b1, 1'b0, 2'b11, 8'hff, 32'b0};
    assign bidir_ie  = {1'b0, 1'b1, 12'b0, 32'hffffffff};

    wire _unused = &{core_rst_n, input_in[3:2], bidir_in[45:32], analog};
endmodule

`default_nettype wire
