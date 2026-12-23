// SPDX-License-Identifier: Apache-2.0
// Reference queue: collect five words, then offer eight rows in order.
// Observe the payload registers only where valid to strengthen induction.
module sherry(input wire clk, rst_n, clear, available, take, skip, input wire [31:0] word);
    wire ready, valid, last, full;
    wire [15:0] nz, neg, two;
    wire [1:0] shift;
    wire [159:0] fill_buf, emit_buf;
    wire [2:0] fill_idx, emit_idx;
    fp32_weight_unpack dut(
        .clk(clk), .rst_n(rst_n), .clear(clear), .wformat(3'd2), .skip_slices(skip),
        .word_valid(available), .word_ready(ready), .word_data(word),
        .row_valid(valid), .row_ready(take), .w_nz(nz), .w_neg(neg), .w_two(two),
        .w_shift(shift), .w_last_slice(last), .hold_full(full),
        .fill_buf(fill_buf), .emit_buf(emit_buf), .fill_idx(fill_idx), .emit_idx(emit_idx)
    );

    reg started = 0;
    reg [2:0] filled;
    reg [3:0] left;
    reg [159:0] pending, active;
    wire push = available && ready;
    wire [159:0] appended = push ? {word, pending[159:32]} : pending;
    wire [2:0] count = filled + push;
    wire [3:0] remain = left - (valid && take);
    wire load = count == 5 && remain == 0;
    wire [2:0] row = 8 - left;
    wire [31:0] got, expected;
    for (genvar lane = 0; lane < 16; lane++) begin
        wire [7:0] quartet;
        sherry_decode ref_code(.code(active[80*row[2] + 5*lane +: 5]), .quartet(quartet));
        assign expected[lane*2 +: 2] = quartet[2*row[1:0] +: 2];
        assign got[lane*2 +: 2] = !nz[lane] ? 2'd1 : neg[lane] ? 2'd0 : 2'd2;
    end

    always @(posedge clk) begin
        if (!started) assume(!rst_n);
        started <= 1;
        if (!rst_n || clear) begin
            assert(!valid && !ready);
            filled <= 0;
            left <= 0;
        end else begin
            assert(filled <= 5 && left <= 8 && !(filled == 5 && left == 0));
            assert(full == (filled == 5) && fill_idx == (full ? 0 : filled));
            assert(ready == (filled < 5) && valid == (left != 0));
            if (valid) begin
                assert(emit_idx == row && emit_buf == active);
                control: assert(!two && !shift && last);
                weights: assert(got == expected);
            end
            filled <= load ? 0 : count;
            left <= load ? 8 : remain;
            pending <= appended;
            if (load) active <= appended;
            cover(load && left == 1 && push);
            cover(load && left == 1 && !push);
        end
    end
    for (genvar i = 1; i <= 5; i++) begin
        always @(posedge clk)
            if (rst_n && !clear && filled == i)
                assert(fill_buf[0 +: 32*i] == pending[159 -: 32*i]);
    end
endmodule
