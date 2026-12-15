// SPDX-License-Identifier: Apache-2.0
// A four-entry shift queue independent of the RTL ring pointers. Prove order
// with arbitrary one-bit tags on each reply. Each returned word carries that
// tag on all 32 bits. Ready, fetch, consumer stalls and reset are unconstrained.
`default_nettype none
module fetch_proof (
    input wire clk, rst_n, clear, paired, fetch_w, fetch_x,
    input wire w_ready, x_ready, word_ready, pair_ready, metadata,
    input wire wt, xt, input wire [7:0] w_words_per_block
);
    wire w_valid, x_valid, word_valid, pair_valid, x_reply;
    wire [31:0] word_data, x_word_a, x_word_b;
    reg [2:0] wp, xp; // three-clock accepted read pipeline
    wire wg = w_valid && w_ready;
    wire xg = x_valid && x_ready;
    // No metadata replies may interleave with outstanding X replies.
    operand_fetch #(.RECYCLE(1)) dut (
        .clk_mac(clk), .w_base(10'd0), .x_base(9'd0), .x_stride(9'd8),
        .w_addr(), .x_addr(), .w_reply(wp[2]), .bank2_reply(xp[2] || (metadata && xp==0)),
        .w_data({32{wt}}), .x_data({32{xt}}), .*
    );

    reg [3:0] wq, xq; // oldest returned word at bit zero
    reg [3:0] nw, nx;
    wire [3:0] take_w = word_valid && word_ready ? 1 : 0;
    wire [3:0] take_x = pair_valid && pair_ready ? (paired ? 2 : 1) : 0;
    wire [3:0] used_w = nw + wp[0] + wp[1] + wp[2];
    wire [3:0] used_x = nx + xp[0] + xp[1] + xp[2];
    // Explore arbitrary grants for safety. For coverage, reach the corner
    // cases even with at most one grant per cycle as in the real arbiter.
    reg serialized = 1, started = 0;
    always @(posedge clk) begin
        started <= 1;
        if (!started) assume(!rst_n);
        if (rst_n && clear) assume(!(wg || xg || |wp || |xp));
        if (!rst_n || clear) begin
            serialized <= 1;
            wp <= 0; xp <= 0;
            wq <= 0; xq <= 0;
            nw <= 0; nx <= 0;
        end else begin
            assert(used_w <= 4 && used_x <= 4);
            assert(take_w <= nw && take_x <= nx);
            assert(used_w - take_w + wg <= 4);
            assert(used_x - take_x + xg <= 4);
            assert(x_reply == xp[2]);
            assert(word_valid == (nw != 0));
            assert(pair_valid == (nx >= (paired ? 2 : 1)));
            if (word_valid) assert(word_data == {32{wq[0]}});
            if (pair_valid) assert(x_word_a == {32{xq[0]}});
            if (pair_valid && paired) assert(x_word_b == {32{xq[1]}});
            wp <= {wp[1:0],wg};
            xp <= {xp[1:0],xg};
            nw <= nw - take_w + wp[2];
            nx <= nx - take_x + xp[2];
            wq <= (wq >> take_w) | ({3'b0,wp[2] && wt} << (nw-take_w));
            xq <= (xq >> take_x) | ({3'b0,xp[2] && xt} << (nx-take_x));
            if (wg && xg) serialized <= 0;
            if (serialized && !(wg && xg)) begin
                cover(used_w==4 && |take_w && wg && wp[2]);
                cover(used_w==4 && used_x==4 && take_x==2 && |take_w);
                cover(xg && wp[2] && |take_w);
            end
        end
    end
endmodule
`default_nettype wire
