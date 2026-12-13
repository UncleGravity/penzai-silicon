// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// A grant reserves a slot until the compute stage consumes the word.
// The X queue stores alternating A/B words, consumed together for a pair.
module operand_fetch #(parameter bit RECYCLE = 0) (
    input wire clk, clk_mac, rst_n, clear, paired,
    input wire fetch_w, fetch_x,
    input wire [7:0] w_words_per_block,
    input wire [9:0] w_base,
    input wire [8:0] x_base, x_stride,

    output wire w_valid, x_valid,
    output wire [9:0] w_addr, x_addr,
    input wire w_ready, x_ready,
    input wire w_reply, bank2_reply,
    input wire [31:0] w_data, x_data,
    output wire x_reply,

    output wire word_valid, pair_valid,
    output wire [31:0] word_data, x_word_a, x_word_b,
    input wire word_ready, pair_ready
);
    // Credit-reserved 4-entry FIFOs for W words (Bank 0/1) and X words (Bank 2)
    logic [31:0] w_fifo [0:3];
    logic [1:0]  w_fhead, w_ftail;
    logic [2:0]  w_fcount, w_inflight;
    logic [7:0]  w_req_cnt;

    logic [31:0] x_fifo [0:3];
    logic [1:0]  x_fhead, x_ftail;
    logic [2:0]  x_fcount, x_inflight;
    logic [4:0]  x_req_cnt;

    // A simultaneous pop frees a slot for a future reply, even when
    // four words have already been reserved. No SRAM ready feedback.
    wire w_fifo_pop = word_valid && word_ready;
    assign w_valid = fetch_w && w_req_cnt < w_words_per_block &&
                     ({1'b0,w_fcount} + {1'b0,w_inflight} < 4'd4 || (RECYCLE && w_fifo_pop));
    assign x_valid = fetch_x && x_req_cnt < (paired ? 5'd16 : 5'd8) &&
                     {1'b0,x_fcount} + {1'b0,x_inflight} < 4'd4;
    assign w_addr = w_base + {2'd0,w_req_cnt};
    assign x_addr = {1'b0,x_base} +
        (paired ? {7'd0,x_req_cnt[3:1]} : {7'd0,x_req_cnt[2:0]}) +
        ((paired && x_req_cnt[0]) ? {1'b0,x_stride} : 10'd0);

    assign word_valid = w_fcount != 0;
    assign pair_valid = x_fcount >= (paired ? 2 : 1);
    assign word_data = w_fifo[w_fhead];
    assign x_word_a = x_fifo[x_fhead];
    assign x_word_b = x_fifo[x_fhead+2'd1];

    wire w_bank_acc = w_valid && w_ready;
    wire x_bank_acc = x_valid && x_ready;
    wire x_fifo_pop = pair_valid && pair_ready;
    // Any prefetched X responses precede SX/SW responses on bank 2.
    assign x_reply = bank2_reply && x_inflight != 0;
    always_ff @(posedge clk_mac) begin
        if (w_reply) w_fifo[w_ftail] <= w_data;
        if (x_reply) x_fifo[x_ftail] <= x_data;
    end

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            w_fhead <= 2'd0; w_ftail <= 2'd0; w_fcount <= 3'd0; w_inflight <= 3'd0; w_req_cnt <= 8'd0;
            x_fhead <= 2'd0; x_ftail <= 2'd0; x_fcount <= 3'd0; x_inflight <= 3'd0; x_req_cnt <= 5'd0;
        end else if (clear) begin
            w_fhead <= 2'd0; w_ftail <= 2'd0; w_fcount <= 3'd0; w_inflight <= 3'd0; w_req_cnt <= 8'd0;
            x_fhead <= 2'd0; x_ftail <= 2'd0; x_fcount <= 3'd0; x_inflight <= 3'd0; x_req_cnt <= 5'd0;
        end else begin
            // W request/response/FIFO bookkeeping
            if (w_bank_acc) w_req_cnt <= w_req_cnt + 8'd1;
            case ({w_bank_acc, w_reply})
                2'b10: w_inflight <= w_inflight + 3'd1;
                2'b01: w_inflight <= w_inflight - 3'd1;
                default: begin end
            endcase
            if (w_reply) w_ftail <= w_ftail + 2'd1;
            if (w_fifo_pop) w_fhead <= w_fhead + 2'd1;
            case ({w_reply, w_fifo_pop})
                2'b10: w_fcount <= w_fcount + 3'd1;
                2'b01: w_fcount <= w_fcount - 3'd1;
                default: begin end
            endcase

            // X request/response/FIFO bookkeeping
            if (x_bank_acc) x_req_cnt <= x_req_cnt + 5'd1;
            case ({x_bank_acc, x_reply})
                2'b10: x_inflight <= x_inflight + 3'd1;
                2'b01: x_inflight <= x_inflight - 3'd1;
                default: begin end
            endcase
            if (x_reply) x_ftail <= x_ftail + 2'd1;
            if (x_fifo_pop) x_fhead <= x_fhead + (paired ? 2'd2 : 2'd1);
            x_fcount <= x_fcount + {2'b0,x_reply} -
                        (x_fifo_pop ? (paired ? 3'd2 : 3'd1) : 3'd0);
        end
    end
endmodule

`default_nettype wire
