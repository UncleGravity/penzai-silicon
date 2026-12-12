// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Four reset clocks followed by four settling clocks. Host and engine inputs
// are unrestricted. This checks sampled bits, not glitches between clocks.
module return_release (
    input wire clk, rst_n, h2c_valid, c2h_ready,
    input wire mem_ready, mem_rsp_valid, job_start_ready,
    input wire compute_busy, compute_faulted, last_valid, active_wbank,
    input wire [7:0] last_done_status,
    input wire [31:0] h2c_data, mem_rdata, cycles_total, cycles_compute,
    input wire [31:0] cycles_wait, sram_ops
);
    wire [7:0] c2h_data;
    wire [31:0] rx_data;
    wire rx_valid, rx_ready, c2h_valid, core_rst_n;

    link_frontend frontend (
        .clk, .rst_n, .h2c_data, .h2c_valid,
        .rx_data, .rx_valid, .rx_ready, .core_rst_n
    );
    fp32_memory_controller controller (
        .clk, .rst_n(core_rst_n), .h2c_data(rx_data), .h2c_valid(rx_valid),
        .h2c_ready(rx_ready), .c2h_data, .c2h_valid, .c2h_ready,
        .mem_ready, .mem_rsp_valid, .mem_rdata, .job_start_ready,
        .compute_busy, .compute_faulted, .last_valid, .active_wbank,
        .last_done_status, .cycles_total, .cycles_compute, .cycles_wait, .sram_ops
    );

    // An initial one cannot count as a sampled low. Check the state before
    // each settling edge and after the fourth, when traffic may resume.
    logic [7:0] history = 8'hff;
    always @(posedge clk) begin
        history <= {history[6:0], rst_n};
        if (rst_n) begin
            if (history[3:0] == 4'b0000 || history[4:0] == 5'b00001) begin
                assert(!core_rst_n);
                assert({c2h_valid, c2h_data} == 9'd0);
            end
            if (history[5:0] == 6'b000011 || history[6:0] == 7'b0000111 ||
                history == 8'b00001111) begin
                assert(core_rst_n);
                assert({c2h_valid, c2h_data} == 9'd0);
            end
            cover(history == 8'b00001111 && core_rst_n);
        end
    end
endmodule

`default_nettype wire
