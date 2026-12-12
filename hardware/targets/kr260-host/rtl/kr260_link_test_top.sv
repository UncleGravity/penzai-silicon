// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Standalone prototype exerciser. All traffic and enables default off in VIO.
module kr260_link_test_top #(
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

    wire clk, ps_reset_n, debug_reset_n, start, stop, stall_enable, compute_enable;
    wire enable_requested;
    wire [31:0] repetitions, tx_data, completed_pairs, first_error_index;
    wire [63:0] verified_bytes;
    wire tx_valid, tx_ready, rx_valid, rx_ready, active, busy, done, failed;
    wire [7:0] rx_data, error_code, expected_byte, actual_byte;
    wire [3:0] state_debug;
    wire run_reset_n = ps_reset_n && debug_reset_n && if_enable;

`ifdef HOST_PHASE_SWEEP
    wire sample_clk, phase_apply, phase_locked, phase_settled, phase_busy, phase_fault;
    wire signed [8:0] phase_target, phase_steps;
`ifdef HOST_DELAYED_CLOCK
    wire launch_clk;
`ifdef HOST_DUTY_CLOCK
    wire late_launch_clk;
`endif
`endif
    kr260_sample_clock sampling_clock (
        .clk(clk), .rst_n(ps_reset_n),
        .disarmed(!enable_requested && !debug_reset_n),
        .apply(phase_apply), .target_steps(phase_target), .sample_clk(sample_clk),
`ifdef HOST_DELAYED_CLOCK
        .launch_clk(launch_clk),
`ifdef HOST_DUTY_CLOCK
        .late_launch_clk(late_launch_clk),
`endif
`endif
        .locked(phase_locked), .settled(phase_settled), .busy(phase_busy),
        .fault(phase_fault), .phase_steps(phase_steps)
    );
    assign if_enable = enable_requested && phase_settled && !phase_fault;
`else
    assign if_enable = enable_requested;
`endif

    host_ps ps (.pl_clk0(clk), .pl_resetn0(ps_reset_n));
    host_vio debug_io (
        .clk(clk),
        .probe_out0(debug_reset_n), .probe_out1(enable_requested),
        .probe_out2(start), .probe_out3(stop),
        .probe_out4(repetitions), .probe_out5(stall_enable),
        .probe_out6(compute_enable),
`ifdef HOST_PHASE_SWEEP
        .probe_out7(phase_target), .probe_out8(phase_apply),
        .probe_in8(phase_steps),
        .probe_in9({phase_fault, phase_busy, phase_settled, phase_locked}),
`endif
        .probe_in0({failed, done, busy, active}),
        .probe_in1(completed_pairs), .probe_in2(verified_bytes),
        .probe_in3(error_code), .probe_in4(first_error_index),
        .probe_in5({expected_byte, actual_byte}),
        .probe_in6(state_debug),
        .probe_in7({if_power_good_n, spi_miso, 1'b0, c2h_clk})
    );
    link_test_engine engine (
        .clk(clk), .rst_n(run_reset_n), .link_active(active),
        .start(start), .stop(stop), .repetitions(repetitions),
        .stall_enable(stall_enable), .compute_enable(compute_enable),
        .tx_data(tx_data), .tx_valid(tx_valid), .tx_ready(tx_ready),
        .rx_data(rx_data), .rx_valid(rx_valid), .rx_ready(rx_ready),
        .busy(busy), .done(done), .failed(failed),
        .completed_pairs(completed_pairs), .verified_bytes(verified_bytes),
        .error_code(error_code), .first_error_index(first_error_index),
        .expected_byte(expected_byte), .actual_byte(actual_byte),
        .state_debug(state_debug)
    );
    stream_link_host #(.QUARTER_CYCLES(QUARTER_CYCLES)) bridge (
        .clk(clk), .rst_n(run_reset_n),
        .pin_enable(run_reset_n),
`ifdef HOST_PHASE_SWEEP
        .sample_clk(sample_clk),
`ifdef HOST_DELAYED_CLOCK
        .launch_clk(launch_clk),
`ifdef HOST_DUTY_CLOCK
        .late_launch_clk(late_launch_clk),
`endif
`endif
`endif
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
