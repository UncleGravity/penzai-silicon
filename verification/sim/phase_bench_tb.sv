`timescale 1ps/1ps
`default_nettype none

// Digital control model only: Vivado's routed clock reports establish physical
// timing. These primitives deliberately expose lock/ack failures to the tests.
module BUFG(input wire I, output wire O);
    assign O = I;
endmodule

module MMCME4_ADV #(
    parameter real CLKIN1_PERIOD = 10.0,
    parameter integer DIVCLK_DIVIDE = 1,
    parameter real CLKFBOUT_MULT_F = 10.0, CLKOUT0_DIVIDE_F = 10.0,
    parameter real CLKOUT0_PHASE = 0.0, CLKOUT0_DUTY_CYCLE = 0.5,
    parameter CLKOUT0_USE_FINE_PS = "TRUE", CLKFBOUT_USE_FINE_PS = "FALSE",
    parameter COMPENSATION = "AUTO", STARTUP_WAIT = "FALSE"
) (
    input wire CLKIN1, CLKIN2, CLKINSEL, CLKFBIN, PSCLK, PSEN, PSINCDEC,
    input wire [6:0] DADDR,
    input wire DCLK, DEN, DWE, PWRDWN, RST,
    input wire [15:0] DI,
    output wire CLKFBOUT, CLKOUT0,
    output reg LOCKED = 0, PSDONE = 0
);
    integer lock_cycles = 0, acknowledge = 0, model_steps = 0;
    reg sample_wave = 0;
    assign CLKFBOUT = CLKIN1;
    assign CLKOUT0 = RST ? 1'b0 : sample_wave;
    always @(posedge CLKIN1) begin
        sample_wave <= #(5000.0 + model_steps * 1000.0 / 56.0) 1'b0;
        sample_wave <= #(10000.0 + model_steps * 1000.0 / 56.0) 1'b1;
    end
    always @(posedge PSCLK or posedge RST) begin
        if (RST) begin
            LOCKED <= 0;
            PSDONE <= 0;
            lock_cycles <= 0;
            acknowledge <= 0;
            model_steps <= 0;
        end else begin
            PSDONE <= 0;
            if (phase_bench_tb.deny_lock || phase_bench_tb.drop_lock) LOCKED <= 0;
            else if (lock_cycles == 4) LOCKED <= 1;
            else lock_cycles <= lock_cycles + 1;
            if (PSEN) begin
                if (acknowledge != 0) $fatal(1, "Overlapping phase requests");
                model_steps <= model_steps + (PSINCDEC ? 1 : -1);
                acknowledge <= 4;
            end else if (acknowledge != 0) begin
                acknowledge <= acknowledge - 1;
                if (acknowledge == 1 && !phase_bench_tb.suppress_ack) PSDONE <= 1;
            end
        end
    end
endmodule

module host_ps(output wire pl_clk0, pl_resetn0);
    assign pl_clk0 = phase_bench_tb.clk;
    assign pl_resetn0 = phase_bench_tb.rst_n;
endmodule

module host_vio(
    input wire clk,
    output wire probe_out0, probe_out1, probe_out2, probe_out3,
    output wire [31:0] probe_out4,
    output wire probe_out5, probe_out6,
    output wire [8:0] probe_out7,
    output wire probe_out8,
    input wire [3:0] probe_in0,
    input wire [31:0] probe_in1,
    input wire [63:0] probe_in2,
    input wire [7:0] probe_in3,
    input wire [31:0] probe_in4,
    input wire [15:0] probe_in5,
    input wire [3:0] probe_in6, probe_in7,
    input wire [8:0] probe_in8,
    input wire [3:0] probe_in9
);
    assign probe_out0 = phase_bench_tb.release_reset;
    assign probe_out1 = phase_bench_tb.enable_requested;
    assign probe_out2 = 1'b0;
    assign probe_out3 = 1'b0;
    assign probe_out4 = 32'd1;
    assign probe_out5 = 1'b0;
    assign probe_out6 = 1'b0;
    assign probe_out7 = phase_bench_tb.target_steps;
    assign probe_out8 = phase_bench_tb.apply;
endmodule

module phase_bench_tb #(
    parameter integer QUARTER_CYCLES = 1
)(
    input wire clk, rst_n, release_reset, enable_requested, apply,
    input wire signed [8:0] target_steps,
    input wire deny_lock, drop_lock, suppress_ack,
    input wire [7:0] c2h_data,
    input wire c2h_valid, h2c_ready,
    output wire link_clk, reset_n, if_enable
);
    wire [31:0] h2c_data;
    wire h2c_valid, c2h_ready, spi_cs_n, spi_sclk, spi_mosi, irq_guard;
    always @(posedge clk)
        if (irq_guard !== 1'b0) $fatal(1, "J21.11 must stay low in the polling image");
    kr260_link_test_top #(.QUARTER_CYCLES(QUARTER_CYCLES)) top (
        .h2c_data(h2c_data), .h2c_valid(h2c_valid), .h2c_ready(h2c_ready),
        .c2h_data(c2h_data), .c2h_valid(c2h_valid), .c2h_ready(c2h_ready),
        .link_clk(link_clk), .reset_n(reset_n), .if_enable(if_enable),
        .if_power_good_n(1'b0), .spi_cs_n(spi_cs_n), .spi_sclk(spi_sclk),
        .spi_mosi(spi_mosi), .spi_miso(1'b0), .irq(irq_guard), .c2h_clk(1'b0)
    );
endmodule
`default_nettype wire
