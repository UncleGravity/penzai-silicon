// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Implementation fixture, not the final software-facing KR260 image.
// VIO keeps every host data bit variable for meaningful placement and timing.
// It is not a transaction API: held tx_valid can enqueue multiple words.
module kr260_timing_top #(
    parameter integer QUARTER_CYCLES = 25
) (
    output wire [31:0] h2c_data,
    output wire h2c_valid,
    input wire h2c_ready,
    input wire [7:0] c2h_data,
    input wire c2h_valid,
    output wire c2h_ready,
    output wire link_clk, reset_n,
    output wire if_enable,
    input wire if_power_good_n,
    output wire spi_cs_n, spi_sclk, spi_mosi,
    input wire spi_miso, c2h_clk,
    output wire irq
);
    // J21.11 is a quiet guard on the polling board. U2 must be isolated (R80 absent).
    assign irq = 1'b0;

    wire clk, ps_reset_n, debug_reset_n;
    wire [31:0] tx_data;
    wire tx_valid, tx_ready, rx_valid, rx_ready, active;
    wire [7:0] rx_data;

    host_ps ps (.pl_clk0(clk), .pl_resetn0(ps_reset_n));
    host_vio debug_io (
        .clk(clk),
        .probe_out0(tx_data), .probe_out1(tx_valid),
        .probe_out2(rx_ready), .probe_out3(debug_reset_n),
        .probe_out4(if_enable),
        .probe_in0(tx_ready), .probe_in1(rx_data),
        .probe_in2(rx_valid), .probe_in3(active),
        .probe_in4({if_power_good_n, spi_miso, 1'b0, c2h_clk})
    );

    stream_link_host #(.QUARTER_CYCLES(QUARTER_CYCLES)) bridge (
        .clk(clk), .rst_n(ps_reset_n && debug_reset_n && if_enable),
        .pin_enable(ps_reset_n && debug_reset_n && if_enable),
        .tx_data(tx_data), .tx_valid(tx_valid), .tx_ready(tx_ready),
        .rx_data(rx_data), .rx_valid(rx_valid), .rx_ready(rx_ready),
        .active(active), .stop_ready(), .link_clk(link_clk), .link_rst_n(reset_n),
        .h2c_data(h2c_data), .h2c_valid(h2c_valid), .h2c_ready(h2c_ready),
        .c2h_data(c2h_data), .c2h_valid(c2h_valid), .c2h_ready(c2h_ready)
    );
    assign spi_cs_n = 1'b1;
    assign spi_sclk = 1'b0;
    assign spi_mosi = 1'b0;
endmodule

`default_nettype wire
