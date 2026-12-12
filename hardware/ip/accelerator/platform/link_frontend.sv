// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Registered board ingress and the single local reset-release synchronizer.
// Return data/VALID/IRQ remain the controller's existing output registers:
// their handshake still means physical host acceptance, not local enqueue.
module link_frontend (
    input wire clk,
    input wire rst_n,
    input wire [31:0] h2c_data,
    input wire h2c_valid,
    output logic h2c_ready,
    output wire [31:0] rx_data,
    output wire rx_valid,
    input wire rx_ready,
    output wire core_rst_n,
    output wire rx_closed
);
`ifdef SYNCHRONOUS_STATE_RESET
    // Matrix ASIC profile uses characterized ordinary DFFs. Hold reset low
    // across at least three rising edges; release remains a two-edge sequence.
    logic [1:0] reset_sync;
    always_ff @(posedge clk) begin
        reset_sync <= {reset_sync[0], rst_n};
    end
`else
    (* async_reg = "true" *) logic [1:0] reset_sync;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_sync <= 2'b00;
        else reset_sync <= {reset_sync[0], 1'b1};
    end
`endif
`ifdef SYNCHRONOUS_STATE_RESET
    assign core_rst_n = rst_n && reset_sync[1];
`else
    assign core_rst_n = reset_sync[1];
`endif

    logic [1:0] ingress_count;
    logic ready_reg;
`ifdef SYNCHRONOUS_STATE_RESET
    assign h2c_ready = core_rst_n && ready_reg;
`else
    assign h2c_ready = ready_reg;
`endif
    wire ingress_push = h2c_valid && h2c_ready;
    wire ingress_pop = ingress_count != 0 && rx_ready;
    wire [1:0] ingress_next_count = ingress_count + {1'b0, ingress_push}
        - {1'b0, ingress_pop};
    assign rx_valid = ingress_count != 0;
    // Include the last outstanding registered READY grant in the handoff.
    assign rx_closed = core_rst_n && !h2c_ready && ingress_count == 0 && !ingress_push;

`ifdef MATMUL_SINGLE_LOAD_INGRESS
    // All pad data enters one register. Preserve its stalled word locally
    // when the last outstanding READY grant accepts a second word.
    logic [31:0] newest_word, older_word;
    always_ff @(posedge clk) begin
        if (ingress_push) newest_word <= h2c_data;
        if (ingress_push && rx_valid && !ingress_pop)
            older_word <= newest_word;
    end
    assign rx_data = ingress_count == 2'd2 ? older_word : newest_word;
`else
    logic [31:0] ingress [0:1];
    logic ingress_head, ingress_tail;
    assign rx_data = ingress[ingress_head];
    always_ff @(posedge clk) begin
        if (ingress_push) ingress[ingress_tail] <= h2c_data;
    end
`endif
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge core_rst_n) begin
`endif
        if (!core_rst_n) begin
`ifndef MATMUL_SINGLE_LOAD_INGRESS
            ingress_head <= 1'b0;
            ingress_tail <= 1'b0;
`endif
            ingress_count <= 2'd0;
            ready_reg <= 1'b0;
        end else begin
            ingress_count <= ingress_next_count;
`ifndef MATMUL_SINGLE_LOAD_INGRESS
            if (ingress_push) ingress_tail <= ~ingress_tail;
            if (ingress_pop) ingress_head <= ~ingress_head;
`endif
            ready_reg <= rx_ready && ingress_next_count < 2'd2;
        end
    end
endmodule

`default_nettype wire
