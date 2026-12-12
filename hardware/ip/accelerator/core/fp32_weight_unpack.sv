// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Double-buffered, zero-bubble 16-lane weight unpacker & Radix-4 Modified Booth
// recoder for Profile-2 Rev 2 (docs/spec/fp32-block-matmul.md).
// Consumes 32-bit words from the active weight bank and emits 16-lane shift-add
// controls (w_nz, w_neg, w_two, w_shift, w_last_slice):
//   wformat == 3'd0 (Q1_0):     1 word  -> 2 rows   (1 slice/row; 0=-1, 1=+1)
//   wformat == 3'd1 (Q2_0):     1 word  -> 1 row    (1 slice/row; 00=-1, 01=0, 10=+1, 11=0)
//   wformat == 3'd2 (SHERRY34): 5 words -> 8 rows   (1 slice/row; two 80-bit 16-lane quartets)
//   wformat == 3'd3 (Q4_0):     2 words -> 2 slices (Radix-4 Booth on GGUF q-8 in [-8,+7])
//   wformat == 3'd4 (Q8_0):     4 words -> 4 slices (Radix-4 Booth on signed INT8 [-128,+127])
// Payload buffers omit reset to keep cold-start switching minimal.
module fp32_weight_unpack (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clear,
    input  wire [2:0]  wformat,
    input  wire        skip_slices,

    input  wire        word_valid,
    output wire        word_ready,
    input  wire [31:0] word_data,

    output wire        row_valid,
    input  wire        row_ready,
    output logic [15:0] w_nz,
    output logic [15:0] w_neg,
    output logic [15:0] w_two,
    output logic [1:0]  w_shift,
    output logic        w_last_slice
);
    localparam logic [2:0] FMT_Q1_0   = 3'd0,
                           FMT_Q2_0   = 3'd1,
                           FMT_SHERRY = 3'd2,
                           FMT_Q4_0   = 3'd3,
                           FMT_Q8_0   = 3'd4;

    logic [159:0] emit_buf; // Active chunk being decoded/emitted
    logic [159:0] fill_buf; // Prefetch buffer for next chunk (zero-bubble handoff)
    logic         emitting;
    logic         hold_full;
    logic [2:0]   fill_idx; // 0..4 words accumulated in fill_buf
    logic [2:0]   emit_idx; // 0..7 rows/slices emitted from emit_buf

    wire [2:0] fill_last = (wformat == FMT_SHERRY) ? 3'd4 :
                           (wformat == FMT_Q8_0)   ? 3'd3 :
                           (wformat == FMT_Q4_0)   ? 3'd1 : 3'd0;

    wire [2:0] emit_last = (wformat == FMT_SHERRY) ? 3'd7 :
                           (wformat == FMT_Q8_0)   ? 3'd3 :
                           (wformat == FMT_Q4_0)   ? 3'd1 :
                           (wformat == FMT_Q1_0)   ? 3'd1 : 3'd0;

    assign row_valid  = rst_n && !clear && emitting;
    assign word_ready = rst_n && !clear && !hold_full;

    wire skip_booth  = skip_slices && ((wformat == FMT_Q4_0) || (wformat == FMT_Q8_0));
    wire emit_done   = emitting && row_ready && (skip_booth || (emit_idx == emit_last));
    wire emit_free   = !emitting || emit_done;
    wire w_accept    = word_valid && word_ready;
    wire w_completes = w_accept && (fill_idx == fill_last);

    // Completed chunk combining existing fill_buf words with the final incoming word.
    // Unused upper words are explicitly zeroed so reset-free emit_buf never holds X in 4-state gate sim.
    logic [159:0] completed_chunk;
    always_comb begin
        case (fill_idx)
            3'd0: completed_chunk = {128'd0, word_data};
            3'd1: completed_chunk = {96'd0,  word_data, fill_buf[31:0]};
            3'd2: completed_chunk = {64'd0,  word_data, fill_buf[63:0]};
            3'd3: completed_chunk = {32'd0,  word_data, fill_buf[95:0]};
            default: completed_chunk = {word_data, fill_buf[127:0]};
        endcase
    end

    // Control state (resettable)
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            emitting  <= 1'b0;
            hold_full <= 1'b0;
            fill_idx  <= 3'd0;
            emit_idx  <= 3'd0;
        end else if (clear) begin
            emitting  <= 1'b0;
            hold_full <= 1'b0;
            fill_idx  <= 3'd0;
            emit_idx  <= 3'd0;
        end else begin
            if (emit_free) begin
                if (hold_full) begin
                    emitting  <= 1'b1;
                    emit_idx  <= 3'd0;
                    hold_full <= 1'b0;
                end else if (w_completes) begin
                    emitting  <= 1'b1;
                    emit_idx  <= 3'd0;
                    fill_idx  <= 3'd0;
                    hold_full <= 1'b0;
                end else begin
                    emitting <= 1'b0;
                    emit_idx <= 3'd0;
                    if (w_accept)
                        fill_idx <= fill_idx + 3'd1;
                end
            end else begin
                if (row_ready)
                    emit_idx <= emit_idx + 3'd1;
                if (w_accept) begin
                    if (fill_idx == fill_last) begin
                        hold_full <= 1'b1;
                        fill_idx  <= 3'd0;
                    end else begin
                        fill_idx <= fill_idx + 3'd1;
                    end
                end
            end
        end
    end

    // Payload storage (reset-free; always written before emitting, unused upper bits zeroed on word 0)
    always_ff @(posedge clk) begin
        if (emit_free) begin
            if (hold_full) begin
                emit_buf <= fill_buf;
            end else if (w_completes) begin
                emit_buf <= completed_chunk;
            end else if (w_accept) begin
                case (fill_idx)
                    3'd0: fill_buf <= {128'd0, word_data};
                    3'd1: fill_buf[63:32]   <= word_data;
                    3'd2: fill_buf[95:64]   <= word_data;
                    3'd3: fill_buf[127:96]  <= word_data;
                    default: fill_buf[159:128] <= word_data;
                endcase
            end
        end else if (w_accept) begin
            case (fill_idx)
                3'd0: fill_buf <= {128'd0, word_data};
                3'd1: fill_buf[63:32]   <= word_data;
                3'd2: fill_buf[95:64]   <= word_data;
                3'd3: fill_buf[127:96]  <= word_data;
                default: fill_buf[159:128] <= word_data;
            endcase
        end
    end

    // Combinational 16-lane decode & Radix-4 Modified Booth recoding
    wire [79:0] active_quartet = emit_idx[2] ? emit_buf[159:80] : emit_buf[79:0];
    wire [1:0]  k_in_q         = emit_idx[1:0];
    wire [15:0] active_q1_half = emit_idx[0] ? emit_buf[31:16] : emit_buf[15:0];

    always_comb begin
        w_nz         = 16'd0;
        w_neg        = 16'd0;
        w_two        = 16'd0;
        w_shift      = (wformat == FMT_Q4_0) ? {1'b0, emit_idx[0]} :
                       (wformat == FMT_Q8_0) ? emit_idx[1:0] : 2'd0;
        w_last_slice = skip_booth ? 1'b1 :
                       (wformat == FMT_Q4_0) ? (emit_idx == 3'd1) :
                       (wformat == FMT_Q8_0) ? (emit_idx == 3'd3) : 1'b1;

        for (integer lane = 0; lane < 16; lane = lane + 1) begin
            logic [1:0] q2_code;
            logic [4:0] sh_code;
            logic       sh_neg;
            logic [3:0] q4_nib, w4_s;
            logic [7:0] w8_s;
            logic       b2, b1, b0;

            q2_code = emit_buf[2*lane +: 2];
            sh_code = active_quartet[5*lane +: 5];
            case (k_in_q)
                2'd0: sh_neg = sh_code[2];
                2'd1: sh_neg = (sh_code[1:0] == 2'd0) ? sh_code[2] : sh_code[3];
                2'd2: sh_neg = (sh_code[1:0] <  2'd2) ? sh_code[3] : sh_code[4];
                default: sh_neg = sh_code[4];
            endcase

            // GGUF Q4_0 nibble q in 0..15 -> signed 4-bit w = q - 8 = {~q[3], q[2:0]}
            q4_nib = emit_buf[4*lane +: 4];
            w4_s   = {~q4_nib[3], q4_nib[2:0]};
            w8_s   = emit_buf[8*lane +: 8];

            b2 = 1'b0;
            b1 = 1'b0;
            b0 = 1'b0;
            if (wformat == FMT_Q4_0) begin
                if (emit_idx[0] == 1'b0) begin
                    b2 = w4_s[1]; b1 = w4_s[0]; b0 = 1'b0;
                end else begin
                    b2 = w4_s[3]; b1 = w4_s[2]; b0 = w4_s[1];
                end
            end else begin
                case (emit_idx[1:0])
                    2'd0: begin b2 = w8_s[1]; b1 = w8_s[0]; b0 = 1'b0;    end
                    2'd1: begin b2 = w8_s[3]; b1 = w8_s[2]; b0 = w8_s[1]; end
                    2'd2: begin b2 = w8_s[5]; b1 = w8_s[4]; b0 = w8_s[3]; end
                    default: begin b2 = w8_s[7]; b1 = w8_s[6]; b0 = w8_s[5]; end
                endcase
            end

            case (wformat)
                FMT_Q1_0: begin
                    // GGUF Q1_0: 0=-1, 1=+1
                    w_nz[lane]  = 1'b1;
                    w_neg[lane] = ~active_q1_half[lane];
                    w_two[lane] = 1'b0;
                end
                FMT_Q2_0: begin
                    // GGUF/Penzai Q2_0: 00=-1, 01=0, 10=+1, 11=0
                    w_nz[lane]  = ~q2_code[0];
                    w_neg[lane] = ~q2_code[1];
                    w_two[lane] = 1'b0;
                end
                FMT_SHERRY: begin
                    // SHERRY34: 5-bit [1:0]=zero index, [4:2]=3 signs
                    w_nz[lane]  = (sh_code[1:0] != k_in_q);
                    w_neg[lane] = sh_neg;
                    w_two[lane] = 1'b0;
                end
                default: begin
                    // Radix-4 Modified Booth (Q4_0 and Q8_0):
                    // d = -2*b2 + b1 + b0 in {-2, -1, 0, +1, +2}
                    w_nz[lane]  = (b2 != b1) || (b1 != b0);
                    w_neg[lane] = b2;
                    w_two[lane] = (b2 != b1) && (b1 == b0);
                end
            endcase
        end
    end
endmodule

`default_nettype wire
