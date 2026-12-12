// SPDX-License-Identifier: Apache-2.0
`default_nettype none
// First-silicon bench image only. The stage script supplies the vector ROM.
module matrix_smoke_player #(
    parameter integer PC_BITS = 16,
    parameter integer TIMEOUT_CYCLES = 10000000
) (
    input wire clk, rst_n, link_active, start, stop, stall_enable, compute_enable,
    input wire [31:0] repetitions,
    output wire [31:0] tx_data, output wire tx_valid, input wire tx_ready,
    input wire [7:0] rx_data, input wire rx_valid, output wire rx_ready,
    output wire busy, done, failed,
    output reg [31:0] completed_pairs, first_error_index,
    output reg [63:0] verified_bytes,
    output reg [7:0] error_code, expected_byte, actual_byte,
    output wire [3:0] state_debug
);
    localparam IDLE = 2'd0, RUN = 2'd1, FINISHED = 2'd2, FAILED = 2'd3;
    reg [1:0] state;
    reg [PC_BITS-1:0] pc;
    reg [31:0] watchdog, requested;
    reg previous_start, stop_requested, stalls;
    reg [2:0] phase;
    wire [33:0] beat;
    matrix_smoke_rom vectors (.address(pc), .beat(beat));
    wire send = beat[33:32] == 0;
    wire receive = beat[33:32] == 1;
    assign busy = state == RUN;
    assign done = state == FINISHED;
    assign failed = state == FAILED;
    assign tx_valid = rst_n && busy && send;
    assign tx_data = beat[31:0];
    assign rx_ready = rst_n && busy && receive && (!stalls || phase == 0);
    assign state_debug = {2'b00, state};
    wire rx_fire = rx_valid && rx_ready;

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= IDLE;
            pc <= 0;
            watchdog <= 0;
            requested <= 0;
            previous_start <= 0;
            stop_requested <= 0;
            stalls <= 0;
            phase <= 0;
            completed_pairs <= 0;
            verified_bytes <= 0;
            first_error_index <= 0;
            error_code <= 0;
            expected_byte <= 0;
            actual_byte <= 0;
        end else begin
            previous_start <= start;
            phase <= phase + 1'b1;
            if (state == IDLE && start && !previous_start && link_active && compute_enable) begin
                requested <= repetitions;
                stalls <= stall_enable;
                state <= RUN;
            end else if (busy) begin
                stop_requested <= stop_requested || stop;
                if (!link_active || (rx_valid && !receive) ||
                    (rx_fire && rx_data != beat[7:0]) || watchdog == TIMEOUT_CYCLES-1) begin
                    state <= FAILED;
                    error_code <= !link_active ? 9 : (rx_valid && !receive) ? 8 :
                                  (rx_fire && rx_data != beat[7:0]) ? 5 : 7;
                    first_error_index <= {{(32-PC_BITS){1'b0}}, pc};
                    expected_byte <= beat[7:0];
                    actual_byte <= rx_data;
                end else if (beat[33:32] == 2) begin
                    completed_pairs <= completed_pairs + 1'b1;
                    if (stop || stop_requested || completed_pairs + 1'b1 == requested && requested != 0)
                        state <= FINISHED;
                    pc <= 0;
                    watchdog <= 0;
                end else if (tx_valid && tx_ready || rx_fire) begin
                    pc <= pc + 1'b1;
                    if (rx_fire) verified_bytes <= verified_bytes + 1'b1;
                    watchdog <= 0;
                end else watchdog <= watchdog + 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
