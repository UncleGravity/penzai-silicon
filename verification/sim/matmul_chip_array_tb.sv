// Future PCB reference topology. Package returns are separate nets up to the
// external mux. Changing select has no path to the clock or reset of a package.
`timescale 1ns/1ps
`default_nettype none
module matmul_chip_array_tb #(parameter integer SLOTS = 2) (
    input wire clk, rst_n,
    input wire [SLOTS-1:0] select_onehot,
    input wire [31:0] h2c_data, input wire h2c_valid, output wire h2c_ready,
    output wire [7:0] c2h_data, output wire c2h_valid, input wire c2h_ready,
    output wire irq, output wire [SLOTS-1:0] chip_valid, chip_irq
);
    wire [SLOTS-1:0] ready;
    wire [7:0] data [0:SLOTS-1];
    for (genvar i = 0; i < SLOTS; i++) begin : slots
        matmul_chip_tb package_pins (
            .clk(clk), .rst_n(rst_n), .h2c_data(h2c_data),
            .h2c_valid(select_onehot[i] && h2c_valid), .h2c_ready(ready[i]),
            .c2h_data(data[i]), .c2h_valid(chip_valid[i]),
            .c2h_ready(select_onehot[i] && c2h_ready), .irq(chip_irq[i])
        );

        integer pair_edges = 0;
`ifdef MATMUL_GATE_CHIP
        wire pair_probe = package_pins.chip.\i_chip_core.matrix_fp32.engine.clk_pair ;
`else
        wire pair_probe = package_pins.chip.i_chip_core.matrix_fp32.engine.clk_pair;
`endif
        always @(posedge pair_probe or negedge rst_n)
            if (!rst_n) pair_edges <= 0;
            else pair_edges <= pair_edges + 1;
    end
    reg [10:0] selected_response;
    always @* begin
        selected_response = 11'd0;
        for (integer i = 0; i < SLOTS; i++) begin
            if (select_onehot[i]) selected_response = {ready[i], chip_valid[i], data[i], chip_irq[i]};
        end
    end
    assign {h2c_ready, c2h_valid, c2h_data, irq} = selected_response;
    always @(posedge clk)
        assert ($onehot0(select_onehot)) else $fatal(1, "Multiple targets selected");
endmodule
`default_nettype wire
