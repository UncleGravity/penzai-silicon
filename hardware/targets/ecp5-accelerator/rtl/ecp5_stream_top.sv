// SPDX-License-Identifier: Apache-2.0

`default_nettype none

// Board wrapper for LFE5U-25F-7BG256I. Compile with BEHAVIORAL_SRAM so the
// shared synchronous SRAM model infers FPGA block RAM, retaining its falling-
// edge request registers. Use the same Rev 3 input queue and state reset as
// the chip. Keep the FPGA fabric on one clock without ASIC clock-gate cells.
module ecp5_stream_top (
    input wire link_clk, reset_n,
    input wire [31:0] h2c_data,
    input wire h2c_valid, c2h_ready,
    input wire spi_sclk, spi_mosi, spi_cs_n,
    output wire [7:0] c2h_data,
    output wire h2c_ready, c2h_valid, irq, c2h_clk, spi_miso
);
    wire [45:0] pad_out, pad_oe;

    chip_core #(
        .NUM_INPUT_PADS(4), .NUM_BIDIR_PADS(46), .NUM_ANALOG_PADS(4)
    ) core (
        .clk(link_clk), .rst_n(reset_n),
        .input_in({spi_mosi, spi_sclk, c2h_ready, h2c_valid}),
        .input_pu(), .input_pd(),
        .bidir_in({1'b0, spi_cs_n, 12'b0, h2c_data}),
        .bidir_out(pad_out), .bidir_oe(pad_oe),
        .bidir_cs(), .bidir_sl(), .bidir_ie(), .bidir_pu(), .bidir_pd(),
        .analog()
    );

    for (genvar bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin : data_pads
        assign c2h_data[bit_index] = pad_oe[32 + bit_index]
            ? pad_out[32 + bit_index] : 1'bz;
    end
    assign h2c_ready = pad_oe[40] ? pad_out[40] : 1'bz;
    assign c2h_valid = pad_oe[41] ? pad_out[41] : 1'bz;
    assign spi_miso = pad_oe[42] ? pad_out[42] : 1'bz;
    assign irq = pad_oe[43] ? pad_out[43] : 1'bz;
    assign c2h_clk = pad_oe[45] ? pad_out[45] : 1'bz;
endmodule

`default_nettype wire
