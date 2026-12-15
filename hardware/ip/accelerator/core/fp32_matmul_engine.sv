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

// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// One unpacker supplies a shared Booth digit to two rows of sixteen.
// Only the last slice consumes an activation. A complete word lasts four K.
module compute_array (
    input wire clk, clk_mac, clk_pair, rst_n, clear, run, paired,
    input wire [2:0] d_wformat,
    input wire word_valid, pair_valid,
    input wire [31:0] word_data, x_word_a, x_word_b,
    output wire word_ready, pair_ready,
    output wire mac_fire, complete,
    output wire [335:0] dots_a, dots_b
);
    logic signed [20:0] dot_acc [0:15], dot_other [0:15];
    logic [1:0]  x_byte_sel;

    logic [4:0]  mac_k;
    wire [7:0] x_a = x_word_a[8*x_byte_sel +: 8];
    wire [7:0] x_b = x_word_b[8*x_byte_sel +: 8];
    // Skip high Booth slices only when neither row needs them.
    wire x_zero = !(|x_a) && (!paired || !(|x_b));
    wire        unpack_clear = clear;
    wire        unpack_w_valid = run && word_valid;
    wire        unpack_w_ready;
    wire        unpack_row_valid;
    wire [15:0] unpack_w_nz, unpack_w_neg, unpack_w_two;
    wire [1:0]  unpack_w_shift;
    wire        unpack_last_slice;

    assign mac_fire = run && pair_valid && unpack_row_valid;
    assign word_ready = run && unpack_w_ready;
    assign pair_ready = run && unpack_row_valid && unpack_last_slice && x_byte_sel == 3;
    assign complete = mac_fire && unpack_last_slice && mac_k == 31;
    always_ff @(posedge clk) begin
        if (clear) begin
            x_byte_sel <= 0;
            mac_k <= 0;
        end else if (mac_fire && unpack_last_slice) begin
            x_byte_sel <= x_byte_sel + 2'd1;
            mac_k <= mac_k + 5'd1;
        end
    end
    for (genvar i = 0; i < 16; i++) begin : results
        assign dots_a[i*21+:21] = dot_acc[i];
        assign dots_b[i*21+:21] = dot_other[i];
    end

    fp32_weight_unpack unpacker (
        .clk(clk_mac), .rst_n(rst_n), .clear(unpack_clear), .wformat(d_wformat),
        .skip_slices(x_zero),
        .word_valid(unpack_w_valid), .word_ready(unpack_w_ready), .word_data(word_data),
        .row_valid(unpack_row_valid), .row_ready(mac_fire),
        .w_nz(unpack_w_nz), .w_neg(unpack_w_neg), .w_two(unpack_w_two),
        .w_shift(unpack_w_shift), .w_last_slice(unpack_last_slice)
    );

    function automatic signed [14:0] shifted(input [7:0] x, input [1:0] shift);
        shifted = $signed({{7{x[7]}}, x}) <<< {shift, 1'b0};
    endfunction
    wire signed [14:0] a_base = shifted(x_a, unpack_w_shift);
    wire signed [14:0] b_base = shifted(x_b, unpack_w_shift);

    function automatic signed [20:0] accumulate(
        input signed [20:0] prior,
        input signed [14:0] base,
        input signed [15:0] minus,
        input logic twice,
        input logic negate
    );
        logic signed [15:0] term;
        case ({twice, negate})
            2'b00: term = {base[14], base};
            2'b01: term = minus;
            2'b10: term = {base, 1'b0};
            default: term = {minus[14:0], 1'b0};
        endcase
        accumulate = prior + {{5{term[15]}}, term};
    endfunction

    wire signed [15:0] a_minus = -{a_base[14], a_base};
    wire signed [15:0] b_minus = -{b_base[14], b_base};

    always_ff @(posedge clk_mac) begin
        for (integer l = 0; l < 16; l = l + 1) begin
            if (clear)
                dot_acc[l] <= 21'sd0;
            else if (mac_fire && (|x_a) && unpack_w_nz[l])
                dot_acc[l] <= accumulate(dot_acc[l], a_base, a_minus,
                                         unpack_w_two[l], unpack_w_neg[l]);
        end
    end

    always_ff @(posedge clk_pair) begin
        for (integer l = 0; l < 16; l = l + 1) begin
            if (clear && paired)
                dot_other[l] <= 21'sd0;
            else if (mac_fire && paired && (|x_b) && unpack_w_nz[l])
                dot_other[l] <= accumulate(dot_other[l], b_base, b_minus,
                                           unpack_w_two[l], unpack_w_neg[l]);
        end
    end
endmodule

`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Consume exactly one K32 group. The active row streams to bank 3;
// its partner stays resident and becomes the first row next time.
// With BUFFERED, the producer can reuse its registers after a single push.
module scale_accumulate #(
    parameter bit CONTINUOUS = 1,
    parameter bit BUFFERED = 1,
    parameter bit RESIDENT = 0
) (
    input wire clk, clk_fp, clk_snapshot, rst_n, start,
    input wire paired, second_io, reverse, clear_prior,
    input wire [4:0] panel_cols,
    input wire [9:0] y_base, y_stride,
    input wire [335:0] dots_a, dots_b,
    input wire [15:0] sx_a, sx_b,
    input wire [255:0] weights,
    output logic busy,
    output wire fire, done, fault,

    output wire y_valid, y_write,
    output wire [9:0] y_addr,
    output wire [31:0] y_wdata,
    input wire y_ready, y_reply,
    input wire [31:0] y_data,

    // Tile-level load, store and epilogue have exclusive use when idle.
    input wire load, load_window,
    input wire [1:0] load_group,
    input wire [3:0] load_lane, read_lane,
    input wire [31:0] load_data,
    output wire [31:0] read_data
);
    logic [31:0] prior [0:15];
    logic [31:0] partner [0:15];
    assign read_data = second_io ? partner[read_lane] : prior[read_lane];

    wire [335:0] a, b;
    wire [15:0] sa, sb;
    wire [255:0] sw;
    wire flip, zero_prior;
    if (BUFFERED) begin : handoff
        logic [335:0] ha, hb;
        logic [15:0] hsa, hsb;
        logic [255:0] hsw;
        logic hflip, hzero;
        always_ff @(posedge clk_snapshot) begin
            if (start) begin
                ha <= dots_a;
                if (paired) hb <= dots_b;
                hsa <= sx_a;
                hsb <= sx_b;
                hsw <= weights;
                hflip <= reverse;
                hzero <= clear_prior;
            end
        end
        assign {a,b,sa,sb,sw,flip,zero_prior} = {ha,hb,hsa,hsb,hsw,hflip,hzero};
    end else begin : direct
        wire _unused_clk_snapshot = clk_snapshot;
        assign {a,b,sa,sb,sw,flip,zero_prior} =
            {dots_a,dots_b,sx_a,sx_b,weights,reverse,clear_prior};
    end

    logic second_in, second_out, failed;
    logic [4:0] sent, retired, requested, buffered;
    logic [2:0] reads;
    wire out_valid, in_ready, out_fault;
    wire [3:0] out_lane;
    wire [31:0] result;
    wire spilling = !RESIDENT && busy && paired && !second_out;
    wire fetching = !RESIDENT && busy && paired && !zero_prior;
    wire row = paired && (second_in ^ flip);
    wire [3:0] lane = sent[3:0];

    // The scratchpad returns both reads and writes after three clocks.
    // Reuse lanes already consumed by row A for the prefix of row B.
    // A blocked write holds the entire scaler. Streaming reads only start
    // after the last write, when the scaler can no longer stall.
    wire prefix = !second_out && (CONTINUOUS ? !out_valid : sent < 3);
    wire read_req = fetching && (prefix || second_out) && requested < panel_cols;
    wire reply = y_reply && reads[2];
    wire stream = fetching && second_in && sent >= buffered;
    wire valid = busy && sent < panel_cols && (!stream || reply);
    wire [31:0] old = zero_prior ? 32'd0 : stream ? y_data :
                      RESIDENT && second_in ? partner[lane] : prior[lane];
    wire ready = !spilling || y_ready;
    wire take = out_valid && ready;
    wire row_done = take && retired + 5'd1 == panel_cols;
    assign fire = valid && in_ready;
    assign done = row_done && (!paired || second_out);
    assign fault = done && (failed || out_fault);
    assign y_write = spilling && out_valid;
    assign y_valid = y_write || read_req;
    assign y_addr = y_write ? y_base + (flip ? y_stride : 10'd0) + {6'd0,out_lane}
                            : y_base + (flip ? 10'd0 : y_stride) + {5'd0,requested};
    assign y_wdata = result;

    fp32_block_scaler scaler (
        .clk(clk), .payload_clk(clk_fp), .rst_n(rst_n),
        .in_valid(valid), .in_ready(in_ready), .in_lane(lane),
        .in_dot(row ? b[21*lane+:21] : a[21*lane+:21]),
        .in_sx(row ? sb : sa), .in_sw(sw[16*lane+:16]), .in_acc(old),
        .out_valid(out_valid), .out_ready(ready), .out_lane(out_lane),
        .out_acc(result), .out_fault(out_fault)
    );

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            busy <= 0;
            second_in <= 0;
            second_out <= 0;
            sent <= 0;
            retired <= 0;
            requested <= 0;
            buffered <= 0;
            reads <= 0;
            failed <= 0;
        end else if (start) begin
            busy <= 1;
            second_in <= 0;
            second_out <= 0;
            sent <= 0;
            retired <= 0;
            requested <= 0;
            buffered <= 0;
            reads <= 0;
            failed <= 0;
        end else if (busy) begin
            reads <= {reads[1:0], read_req && y_ready};
            if (read_req && y_ready) requested <= requested + 5'd1;
            if (spilling && reply) buffered <= buffered + 5'd1;
            if (fire) sent <= sent + 5'd1;
            if (paired && !second_in &&
                (CONTINUOUS ? (fire && sent + 5'd1 == panel_cols) : row_done)) begin
                sent <= 0;
                second_in <= 1;
            end
            if (take) begin
                if (out_fault) failed <= 1;
                if (row_done) begin
                    retired <= 0;
                    second_out <= 1;
                    if (done) busy <= 0;
                end else retired <= retired + 5'd1;
            end
        end
    end

    // Resident rows retire in order. Open one four-word group before the
    // write edge, including while waiting for data. Keep the original word
    // enable so bubbles leave the registers alone. Only registered state
    // drives the gates, independent of scratchpad grants and external reset.
    (* keep *) wire [7:0] clk_acc;
`ifdef FP32_PHASE_GATES
    wire [2:0] group_index = load_window ? {second_io,load_group} : {second_out,retired[3:2]};
    logic [7:0] run_acc;
    always_ff @(negedge clk)
        run_acc <= (load_window || busy) ? (8'b1 << group_index) : 8'b0;
    assign clk_acc = {8{clk}} & run_acc;
`else
    wire _unused_acc = ^{load_window,load_group};
    assign clk_acc = {8{clk}};
`endif

    wire acc_write = load || (busy && take);
    wire [4:0] write_index = load ? {second_io,load_lane} : {second_out,out_lane};
    wire [31:0] write_data = load ? load_data : result;
    for (genvar i = 0; i < 16; i++) begin : words
        logic [31:0] a_word, b_word;
        assign prior[i] = a_word;
        assign partner[i] = b_word;
        always_ff @(posedge clk_acc[i/4])
            if (acc_write && write_index == i) a_word <= write_data;
        always_ff @(posedge clk_acc[4+i/4])
            if (acc_write && write_index == 16+i) b_word <= write_data;
    end
`ifdef CHECK_ACC_GATES
    always @(posedge clk) if (rst_n) begin
        assert (RESIDENT && $onehot0(run_acc));
        if (acc_write) assert (run_acc[write_index[4:2]]);
        if (load) assert (!busy);
        if (busy && take) assert (out_lane == retired[3:0]);
    end
`endif
endmodule

`default_nettype wire

// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// V2 two-row engine. The job sequencer owns tile geometry and metadata.
// Fetch, compute and scale own their respective queues and payloads.
// The experiment parameters are constants at elaboration, never runtime modes.
module fp32_matmul_engine #(
    parameter bit OVERLAP = 1'b1,
    parameter bit RECYCLE = 1'b1,
    parameter bit RESIDENT = 1'b1,
    parameter bit CONTINUOUS = 1'b1,
    parameter bit PREFETCH = 1'b1,
    parameter bit BUFFERED = 1'b1
) (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         job_valid,
    output wire         job_ready,
    input  wire [255:0] job_descriptor,
    output wire         done_valid,
    input  wire         done_ready,
    output logic [7:0]  done_status,

    output logic [3:0]   mem_valid,
    input  wire  [3:0]   mem_ready,
    output logic [3:0]   mem_write,
    output logic [39:0]  mem_addr,
    output logic [127:0] mem_wdata,
    output logic [15:0]  mem_wstrb,
    input  wire  [3:0]   mem_rsp_valid,
    input  wire  [127:0] mem_rdata,

    output logic [31:0]  cycles_total,
    output logic [31:0]  cycles_compute,
    output logic [31:0]  cycles_wait
);
    localparam logic [7:0] STATUS_DONE = 8'h01, STATUS_BAD_ARG = 8'h81, STATUS_FAULT = 8'h84;
    localparam logic [2:0] FMT_Q1_0   = 3'd0,
                           FMT_Q2_0   = 3'd1,
                           FMT_SHERRY = 3'd2,
                           FMT_Q4_0   = 3'd3,
                           FMT_Q8_0   = 3'd4;
    localparam logic [1:0] WSC_K64 = 2'd0, WSC_K128 = 2'd1, WSC_K32 = 2'd2;
    localparam logic [1:0] ACT_NONE = 2'd0, ACT_RELU = 2'd1, ACT_SILU = 2'd2;

    typedef enum logic [3:0] {
        IDLE,
        VALIDATE,
        ACC_LOAD,
        BLOCK_SETUP,
        FETCH_SX,
        FETCH_SW,
        MAC_RUN,
        SCALE_RUN,
        ACT_RUN,
        ACC_STORE,
        RQ_SCAN,
        RQ_SX_WRITE,
        RQ_QUANT,
        RQ_X_WRITE,
        RESULT
    } state_t;
    state_t state;

    // Latched descriptor fields (valid during active job)
    logic [255:0] desc;
    wire [7:0]  d_op      = desc[7:0];
    wire        d_first   = desc[8];
    wire [2:0]  d_wformat = desc[11:9];
    wire [1:0]  d_wscale  = desc[13:12];
    wire        d_wbank   = desc[14];
    wire [1:0]  d_act     = desc[16:15];
    wire        d_requant = desc[17];
    wire [7:0]  d_m       = desc[39:32];
    wire [7:0]  d_n       = desc[47:40];
    wire [15:0] d_k       = desc[63:48];

    wire [7:0]  d_n_m1       = d_n - 8'd1;
    wire [2:0]  d_panels     = {1'b0, d_n_m1[5:4]} + 3'd1;
    wire [3:0]  d_blocks     = d_k[8:5]; // 1..8 when d_k in 32..256
    wire [5:0]  d_pb_units   = {3'd0, d_panels} * {2'd0, d_blocks};
    wire        d_wbank_over = ((d_wformat == FMT_Q4_0) && (d_pb_units > 6'd16)) ||
                               ((d_wformat == FMT_Q8_0) && (d_pb_units > 6'd8));
    wire [7:0]  d_mx_blocks  = {3'd0, d_m[4:0]} * {4'd0, d_blocks};
    wire        d_x_over     = (d_mx_blocks > 8'd64);
    wire [9:0]  d_sw_k32     = {6'd0, d_blocks} * {3'd0, d_n[6:0]};
    wire        d_sw_over    = (d_wscale == WSC_K32) && (d_sw_k32 > 10'd256);
    wire        d_rq_bad     = d_requant && (|d_n[4:0]);

    wire desc_bad = (d_op != 8'd4) || (|desc[31:18]) || (|desc[255:64]) ||
                    (d_wformat > FMT_Q8_0) || (d_wscale == 2'd3) || (d_act == 2'd3) ||
                    (d_m == 8'd0) || (d_m > 8'd16) ||
                    (d_n == 8'd0) || (d_n > 8'd64) ||
                    (d_k < 16'd32) || (d_k > 16'd256) || (|d_k[4:0]) ||
                    d_wbank_over || d_x_over || d_sw_over || d_rq_bad;

    // Active tile geometry
    logic [4:0] m_count;       // 1..16
    logic [6:0] n_count;       // 1..64
    logic [3:0] num_blocks;    // K/32 in 1..8
    logic [1:0] panel_idx;     // 0..3
    logic [6:0] panel_base;    // 0, 16, 32, 48
    logic [4:0] panel_cols;    // 1..16
    logic [4:0] row_idx;       // 0..m_count-1
    logic [2:0] block_idx;     // 0..num_blocks-1
    logic [9:0] row_y_base;    // row_idx * n_count (0..1023)
    logic [8:0] row_x_base;    // row_idx * (k/4)   (0..504)
    logic [9:0] panel_w_base;  // panel_idx * words_per_panel (0..1023)

    wire [7:0] w_words_per_block = (d_wformat == FMT_Q1_0)   ? 8'd16  :
                                   (d_wformat == FMT_Q2_0)   ? 8'd32  :
                                   (d_wformat == FMT_SHERRY) ? 8'd20  :
                                   (d_wformat == FMT_Q4_0)   ? 8'd64  : 8'd128;
    wire [10:0] w_words_per_panel = {3'd0, w_words_per_block} * {7'd0, num_blocks};

    // Unpaired tails and fused activations keep the single-row path.
    wire paired = row_idx + 5'd1 < m_count && panel_cols == 16 && d_act == ACT_NONE;
    wire [4:0] next_row = row_idx + (paired ? 5'd2 : 5'd1);
    wire [9:0] y_stride = {3'd0, n_count};
    wire [8:0] x_stride = {2'd0, num_blocks, 3'd0};

    logic io_second, sx_second;
    wire both_local = RESIDENT && paired;
    wire more = {1'b0, block_idx} + 4'd1 < num_blocks;
    wire [9:0] y_base = row_y_base + {3'd0,panel_base};
    // Bank 3 load/store counters
    logic [4:0] acc_req_idx, acc_rsp_idx;
    // Scale fetch state
    logic       sx_req_sent;
    logic [3:0] sw_issued, sw_received;  // At most nine aligned words for 16 lanes.
    logic [31:0] sx_pair, sx_other;
    logic [15:0] sw_f16 [0:15];

    logic        job_fault;
    logic [4:0]  ep_in_lane, ep_out_cnt;

    // Requant (Bank 3 -> Bank 2) FSM registers
    logic [5:0]  rq_sx_idx;      // 0..31 (K32 output block index)
    logic [9:0]  rq_y_base;      // Bank-3 word base for current K32 block
    logic [8:0]  rq_x_base;      // Bank-2 word base for current K32 block
    logic [5:0]  rq_req_idx, rq_rsp_idx;
    logic [2:0]  rq_word_idx;    // 0..7 packed X words per K32 block
    logic [2:0]  rq_sub_req, rq_sub_rsp; // 0..4 elements per packed X word
    logic        rq_sx_sent, rq_x_sent;
    logic [30:0] rq_max_abs;
    logic        rq_cfg_zero;
    logic [7:0]  rq_cfg_max_exp;
    logic [10:0] rq_cfg_recip;
    logic [31:0] rq_x_pack;

    wire [5:0] rq_total_blocks = (n_count == 7'd64) ? {m_count, 1'b0} : {1'b0, m_count};

    wire scale_busy, scale_fire, scale_done, scale_fault;
    logic pending;
    wire lookahead;
    // Only the unpacker needs a clock during reset. Its sampled reset opens
    // the MAC branch by the second rising edge. Keep raw reset off the gates.
`ifdef FP32_PHASE_GATES
    logic run_mac, run_meta, run_fp, run_snapshot, reset_sample;
    always_ff @(posedge clk) reset_sample <= !rst_n;
    always_ff @(negedge clk) begin
        run_mac  <= reset_sample || state == BLOCK_SETUP || state == MAC_RUN ||
                    (PREFETCH && (state == FETCH_SX || state == FETCH_SW || lookahead));
        // Each handoff is already qualified by pending. Keep its payload
        // off the clock used to fetch the next group of scale factors.
        run_snapshot <= pending;
        run_meta <= state == IDLE || state == FETCH_SX || state == FETCH_SW;
        run_fp   <= state == VALIDATE || state == ACC_LOAD ||
                    scale_busy || state == SCALE_RUN || state == ACT_RUN || state == ACC_STORE;
    end
    (* keep *) wire clk_mac;
    (* keep *) wire clk_meta;
    (* keep *) wire clk_snapshot;
    (* keep *) wire clk_fp;
    assign clk_mac  = clk & run_mac;
    assign clk_meta = clk & run_meta;
    assign clk_snapshot = clk & run_snapshot;
    assign clk_fp   = clk & run_fp;
`else
    wire clk_mac = clk, clk_meta = clk, clk_fp = clk, clk_snapshot = clk;
`endif

    wire pair_active = paired && (state == BLOCK_SETUP || state == MAC_RUN);
`ifdef FP32_PHASE_GATES
    logic run_pair;
    always_ff @(negedge clk) run_pair <= pair_active;
    (* keep *) wire clk_pair;
    assign clk_pair = clk & run_pair;
`else
    wire clk_pair = clk;
`endif

    // The next K32 group can borrow the empty operand queues while this
    // group scales. No speculative reads across a row or command boundary.
    wire mac_fire, mac_done;
    wire scale_start = BUFFERED ? (pending && !scale_busy && !job_fault) : mac_done;
    assign lookahead = PREFETCH && !BUFFERED && state == SCALE_RUN && more;

    wire [2:0] fetch_block = block_idx + {2'd0, lookahead};
    wire [9:0] w_base = panel_w_base + ({2'd0,w_words_per_block} * {7'd0,fetch_block});
    wire [8:0] x_base = row_x_base + {3'd0,fetch_block,3'd0};
    wire clear_fifo = PREFETCH && !BUFFERED ?
        (mac_done || (state == BLOCK_SETUP && block_idx == 0)) : state == BLOCK_SETUP;

    wire w_valid, x_valid, x_reply;
    wire [9:0] w_addr, x_addr;
    wire word_valid, word_ready, pair_valid, pair_ready;
    wire [31:0] word_data, x_word_a, x_word_b;
    wire [335:0] dots_a, dots_b;
    wire bank2_meta = mem_rsp_valid[2] && !x_reply;
    operand_fetch #(.RECYCLE(RECYCLE)) fetch (
        .clk(clk), .clk_mac(clk_mac), .rst_n(rst_n), .clear(clear_fifo),
        .paired(paired), .w_words_per_block(w_words_per_block),
        .w_base(w_base), .x_base(x_base), .x_stride(x_stride),
        .fetch_w(state == MAC_RUN || lookahead ||
                 (PREFETCH && (state == FETCH_SX || state == FETCH_SW))),
        .fetch_x(state == MAC_RUN || lookahead),
        .w_valid(w_valid), .x_valid(x_valid), .w_addr(w_addr), .x_addr(x_addr),
        .w_ready(d_wbank ? mem_ready[1] : mem_ready[0]), .x_ready(mem_ready[2]),
        .w_reply(d_wbank ? mem_rsp_valid[1] : mem_rsp_valid[0]),
        .bank2_reply(mem_rsp_valid[2]), .x_reply(x_reply),
        .w_data(d_wbank ? mem_rdata[63:32] : mem_rdata[31:0]), .x_data(mem_rdata[95:64]),
        .word_valid(word_valid), .word_ready(word_ready), .word_data(word_data),
        .pair_valid(pair_valid), .pair_ready(pair_ready), .x_word_a(x_word_a), .x_word_b(x_word_b)
    );

    compute_array array (
        .clk(clk), .clk_mac(clk_mac), .clk_pair(clk_pair), .rst_n(rst_n),
        .clear(state == BLOCK_SETUP), .run(state == MAC_RUN),
        .paired(paired), .d_wformat(d_wformat),
        .word_valid(word_valid), .word_ready(word_ready), .word_data(word_data),
        .pair_valid(pair_valid), .pair_ready(pair_ready), .x_word_a(x_word_a), .x_word_b(x_word_b),
        .mac_fire(mac_fire), .complete(mac_done), .dots_a(dots_a), .dots_b(dots_b)
    );

    wire sx_high = (row_idx[0] && num_blocks[0]) ^ block_idx[0];
    wire sx_other_high = sx_high ^ num_blocks[0];
    wire [15:0] sx_a = sx_high ? sx_pair[31:16] : sx_pair[15:0];
    wire [15:0] sx_b = sx_other_high ? sx_other[31:16] : sx_other[15:0];

    wire [255:0] weights;
    for (genvar j = 0; j < 16; j++) begin : pack_weights
        assign weights[j*16+:16] = sw_f16[j];
    end
    wire y_valid, y_write;
    wire [9:0] y_addr;
    wire [31:0] y_wdata, acc_data;
    // Profile-2 Rev 3 Streaming Epilogue (ReLU / PWL SiLU + K32 INT8 Requant)
    wire        ep_act_in_valid = (state == ACT_RUN) && (ep_in_lane < panel_cols);
    wire        ep_act_out_valid;
    wire [3:0]  ep_act_out_lane;
    wire [31:0] ep_act_out_data;
    wire [15:0] ep_rq_sx_f16;
    wire        ep_rq_is_zero;
    wire [7:0]  ep_rq_max_exp_eff;
    wire [10:0] ep_rq_recip_eff;
    wire [7:0]  ep_rq_q8_out;


    scale_accumulate #(.CONTINUOUS(CONTINUOUS), .BUFFERED(BUFFERED), .RESIDENT(RESIDENT)) scale (
        .clk(clk), .clk_fp(clk_fp), .clk_snapshot(clk_snapshot), .rst_n(rst_n), .start(scale_start),
        .paired(paired), .second_io(both_local && io_second), .reverse(!RESIDENT && block_idx[0]), .clear_prior(d_first && block_idx == 0),
        .panel_cols(panel_cols), .y_base(y_base), .y_stride(y_stride),
        .dots_a(dots_a), .dots_b(dots_b), .sx_a(sx_a), .sx_b(sx_b), .weights(weights),
        .busy(scale_busy), .fire(scale_fire), .done(scale_done), .fault(scale_fault),
        .y_valid(y_valid), .y_write(y_write), .y_addr(y_addr), .y_wdata(y_wdata),
        .y_ready(mem_ready[3]), .y_reply(mem_rsp_valid[3]), .y_data(mem_rdata[127:96]),
        .load_window(state == ACC_LOAD || state == ACT_RUN),
        .load_group(state == ACT_RUN ? ep_out_cnt[3:2] : acc_rsp_idx[3:2]),
        .load((state == ACC_LOAD && mem_rsp_valid[3]) || (state == ACT_RUN && ep_act_out_valid)),
        .load_lane(state == ACT_RUN ? ep_act_out_lane : acc_rsp_idx[3:0]),
        .load_data(state == ACT_RUN ? ep_act_out_data : mem_rdata[127:96]),
        .read_lane(state == ACT_RUN ? ep_in_lane[3:0] : acc_req_idx[3:0]), .read_data(acc_data)
    );

    fp32_epilogue epilogue (
        .clk(clk), .rst_n(rst_n),
        .act_in_valid(ep_act_in_valid), .act_mode(d_act),
        .act_in_lane(ep_in_lane[3:0]), .act_in_data(acc_data),
        .act_out_valid(ep_act_out_valid), .act_out_lane(ep_act_out_lane), .act_out_data(ep_act_out_data),
        .rq_max_abs(rq_max_abs),
        .rq_sx_f16(ep_rq_sx_f16), .rq_is_zero(ep_rq_is_zero),
        .rq_max_exp_eff(ep_rq_max_exp_eff), .rq_recip_eff(ep_rq_recip_eff),
        .rq_y_in(mem_rdata[127:96]),
        .rq_cfg_zero(rq_cfg_zero), .rq_cfg_max_exp(rq_cfg_max_exp), .rq_cfg_recip(rq_cfg_recip),
        .rq_q8_out(ep_rq_q8_out)
    );

    // Scale indices (K up to 256 -> num_blocks 1..8, block_idx 0..7)
    wire [5:0] sx_elem = ({1'b0, row_idx} * {2'd0, num_blocks}) + {3'd0, block_idx};
    wire [5:0] sx_address = sx_elem + (sx_second ? {2'd0,num_blocks} : 6'd0);
    wire [2:0] gw_idx  = (d_wscale == WSC_K32)  ? block_idx :
                         (d_wscale == WSC_K64)  ? {1'b0, block_idx[2:1]} :
                         (d_wscale == WSC_K128) ? {2'b00, block_idx[2]} : 3'd0;
    wire [7:0] sw_base = ({5'd0, gw_idx} * {1'b0, n_count}) + {1'b0, panel_base};
    // A panel starting at an odd halfword takes only the first word's high half.
    wire [3:0] sw_words = panel_cols[4:1] + {3'd0, panel_cols[0] || sw_base[0]};
    wire       sw_high = sw_base[0] && (sw_received == 4'd0);
    wire [4:0] sw_lane = {sw_received, 1'b0} - {4'd0, sw_base[0] && !sw_high};

    // Traverse K inside each row. A new row can reuse the vector only if
    // every block in its predecessor used the same weight scale group.
    // The first block of each new panel or job always reloads the payload.
    wire one_sw_group = (num_blocks == 4'd1) ||
                        ((d_wscale == WSC_K64)  && (num_blocks <= 4'd2)) ||
                        ((d_wscale == WSC_K128) && (num_blocks <= 4'd4));
    wire reuse_sw = (block_idx == 3'd0) ? (one_sw_group && (row_idx != 5'd0)) :
                    ((d_wscale == WSC_K64) && block_idx[0]) ||
                    ((d_wscale == WSC_K128) && (|block_idx[1:0]));

    wire [9:0] y_req_addr = y_base + (io_second ? y_stride : 10'd0) + {5'd0,acc_req_idx};
    assign job_ready  = rst_n && (state == IDLE);
    assign done_valid = rst_n && (state == RESULT);

    always_comb begin
        mem_valid = 4'd0;
        mem_write = 4'd0;
        mem_addr  = 40'd0;
        mem_wdata = 128'd0;
        mem_wstrb = 16'd0;


        if (w_valid) begin
            mem_valid[{1'b0,d_wbank}] = 1'b1;
            if (d_wbank) mem_addr[19:10] = w_addr;
            else mem_addr[9:0] = w_addr;
        end
        if (x_valid) begin
            mem_valid[2] = 1'b1;
            mem_addr[29:20] = x_addr;
        end
        if (y_valid) begin
            mem_valid[3] = 1'b1;
            mem_write[3] = y_write;
            mem_addr[39:30] = y_addr;
            mem_wdata[127:96] = y_wdata;
            mem_wstrb[15:12] = y_write ? 4'hf : 4'h0;
        end
        case (state)
            ACC_LOAD: begin
                if (acc_req_idx < panel_cols) begin
                    mem_valid[3] = 1'b1;
                    mem_addr[39:30] = y_req_addr;
                end
            end
            FETCH_SX: begin
                if (!sx_req_sent) begin
                    mem_valid[2] = 1'b1;
                    mem_addr[29:20] = 10'h280 + {5'd0, sx_address[5:1]};
                end
            end
            FETCH_SW: begin
                if (sw_issued < sw_words) begin
                    mem_valid[2] = 1'b1;
                    mem_addr[29:20] = 10'h200 + {3'd0, sw_base[7:1]} + {6'd0, sw_issued};
                end
            end
            ACC_STORE: begin
                if (acc_req_idx < panel_cols) begin
                    mem_valid[3] = 1'b1;
                    mem_write[3] = 1'b1;
                    mem_addr[39:30] = y_req_addr;
                    mem_wdata[127:96] = acc_data;
                    mem_wstrb[15:12] = 4'hf;
                end
            end
            RQ_SCAN: begin
                if (rq_req_idx < 6'd32) begin
                    mem_valid[3] = 1'b1;
                    mem_addr[39:30] = rq_y_base + {5'd0, rq_req_idx[4:0]};
                end
            end
            RQ_SX_WRITE: begin
                if (!rq_sx_sent) begin
                    mem_valid[2] = 1'b1;
                    mem_write[2] = 1'b1;
                    mem_addr[29:20] = 10'h280 + {5'd0, rq_sx_idx[5:1]};
                    mem_wdata[95:64] = {ep_rq_sx_f16, ep_rq_sx_f16};
                    mem_wstrb[11:8] = rq_sx_idx[0] ? 4'b1100 : 4'b0011;
                end
            end
            RQ_QUANT: begin
                if (rq_sub_req < 3'd4) begin
                    mem_valid[3] = 1'b1;
                    mem_addr[39:30] = rq_y_base + {5'd0, rq_word_idx, rq_sub_req[1:0]};
                end
            end
            RQ_X_WRITE: begin
                if (!rq_x_sent) begin
                    mem_valid[2] = 1'b1;
                    mem_write[2] = 1'b1;
                    mem_addr[29:20] = {1'b0, rq_x_base} + {7'd0, rq_word_idx};
                    mem_wdata[95:64] = rq_x_pack;
                    mem_wstrb[11:8] = 4'hf;
                end
            end
            default: begin end
        endcase
    end

    wire _unused_engine = &{1'b0, OVERLAP, sx_address[0], d_n_m1[7:6], d_n_m1[3:0], panel_idx, w_words_per_panel[10], ACT_RELU, ACT_SILU};

    // Control FSM (synchronous/async reset on control FFs only)
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            state <= IDLE;
            pending <= 0;
            sx_second <= 0;
            io_second <= 0;
            done_status <= STATUS_DONE;
            m_count <= 5'd0;
            n_count <= 7'd0;
            num_blocks <= 4'd0;
            panel_idx <= 2'd0;
            panel_base <= 7'd0;
            panel_cols <= 5'd0;
            row_idx <= 5'd0;
            block_idx <= 3'd0;
            row_y_base <= 10'd0;
            row_x_base <= 9'd0;
            panel_w_base <= 10'd0;
            acc_req_idx <= 5'd0;
            acc_rsp_idx <= 5'd0;
            sx_req_sent <= 1'b0;
            sw_issued <= 4'd0;
            sw_received <= 4'd0;
            ep_in_lane <= 5'd0;
            ep_out_cnt <= 5'd0;
            rq_sx_idx <= 6'd0;
            rq_y_base <= 10'd0;
            rq_x_base <= 9'd0;
            rq_req_idx <= 6'd0;
            rq_rsp_idx <= 6'd0;
            rq_word_idx <= 3'd0;
            rq_sub_req <= 3'd0;
            rq_sub_rsp <= 3'd0;
            rq_sx_sent <= 1'b0;
            rq_x_sent <= 1'b0;
            job_fault <= 1'b0;
            cycles_total <= 32'd0;
            cycles_compute <= 32'd0;
            cycles_wait <= 32'd0;
        end else begin
            if (scale_fault) job_fault <= 1;
            if (BUFFERED && mac_done) pending <= 1;
            if (scale_start || state == RESULT) pending <= 0;
            if (state != IDLE && state != RESULT) begin
                cycles_total <= cycles_total + 32'd1;
                if (mac_fire || scale_fire || ep_act_in_valid) cycles_compute <= cycles_compute + 32'd1;
                else cycles_wait <= cycles_wait + 32'd1;
            end

            case (state)
                IDLE: begin
                    if (job_valid && job_ready) begin
                        cycles_total <= 32'd0;
                        cycles_compute <= 32'd0;
                        cycles_wait <= 32'd0;
                        job_fault <= 1'b0;
                        state <= VALIDATE;
                    end
                end

                VALIDATE: begin
                    if (desc_bad) begin
                        done_status <= STATUS_BAD_ARG;
                        state <= RESULT;
                    end else begin
                        io_second <= 0;
                        m_count <= d_m[4:0];
                        n_count <= d_n[6:0];
                        num_blocks <= d_blocks;
                        panel_idx <= 2'd0;
                        panel_base <= 7'd0;
                        panel_cols <= (d_n > 8'd16) ? 5'd16 : d_n[4:0];
                        row_idx <= 5'd0;
                        row_y_base <= 10'd0;
                        row_x_base <= 9'd0;
                        panel_w_base <= 10'd0;
                        block_idx <= 3'd0;
                        acc_req_idx <= 5'd0;
                        acc_rsp_idx <= 5'd0;
                        if (d_first) state <= BLOCK_SETUP;
                        else state <= ACC_LOAD;
                    end
                end

                ACC_LOAD: begin
                    if (mem_valid[3] && mem_ready[3])
                        acc_req_idx <= acc_req_idx + 5'd1;
                    if (mem_rsp_valid[3]) begin
                        if (acc_rsp_idx + 5'd1 == panel_cols) begin
                            acc_rsp_idx <= 5'd0;
                            block_idx <= 3'd0;
                            acc_req_idx <= 0;
                            io_second <= both_local && !io_second;
                            if (!both_local || io_second) state <= BLOCK_SETUP;
                        end else begin
                            acc_rsp_idx <= acc_rsp_idx + 5'd1;
                        end
                    end
                end

                BLOCK_SETUP: begin
                    sx_req_sent <= 1'b0;
                    sw_issued <= 4'd0;
                    sw_received <= 4'd0;
                    acc_req_idx <= 0;
                    acc_rsp_idx <= 0;
                    sx_second <= paired && sx_high;
                    if (!sx_high || (paired && !sx_other_high)) state <= FETCH_SX;
                    else if (reuse_sw) state <= MAC_RUN;
                    else state <= FETCH_SW;
                end

                FETCH_SX: begin
                    if (mem_valid[2] && mem_ready[2]) sx_req_sent <= 1'b1;
                    if (bank2_meta) begin
                        sx_req_sent <= 1'b0;
                        if (paired && !sx_second && (block_idx == 0 || !sx_other_high))
                            sx_second <= 1;
                        else if (reuse_sw) state <= MAC_RUN;
                        else state <= FETCH_SW;
                    end
                end

                FETCH_SW: begin
                    // Bank 2 replies in order. Retire the entire burst before X fetches.
                    if (mem_valid[2] && mem_ready[2]) sw_issued <= sw_issued + 4'd1;
                    if (bank2_meta) begin
                        sw_received <= sw_received + 4'd1;
                        if (sw_received + 4'd1 == sw_words) state <= MAC_RUN;
                    end
                end


                MAC_RUN: if (mac_done) state <= SCALE_RUN;

                SCALE_RUN: begin
                    // With buffering, wait only for an empty handoff slot.
                    // Keep the current dots stable until accepted. On a late
                    // fault finish outstanding fetches, discarding that group.
                    if (job_fault || scale_fault) begin
                        done_status <= STATUS_FAULT;
                        state <= RESULT;
                    end else if (more && (BUFFERED ? scale_start : scale_done)) begin
                        block_idx <= block_idx + 3'd1;
                        state <= BLOCK_SETUP;
                    end else if (scale_done && !pending) begin
                        if (d_act != ACT_NONE) begin
                            ep_in_lane <= 0;
                            ep_out_cnt <= 0;
                            state <= ACT_RUN;
                        end else begin
                            io_second <= !RESIDENT && paired && !block_idx[0];
                            acc_req_idx <= 0;
                            acc_rsp_idx <= 0;
                            state <= ACC_STORE;
                        end
                    end
                end

                ACT_RUN: begin
                    if (ep_act_in_valid)
                        ep_in_lane <= ep_in_lane + 5'd1;
                    if (ep_act_out_valid) begin
                        if (ep_out_cnt + 5'd1 == panel_cols) begin
                            acc_req_idx <= 5'd0;
                            acc_rsp_idx <= 5'd0;
                            state <= ACC_STORE;
                        end else begin
                            ep_out_cnt <= ep_out_cnt + 5'd1;
                        end
                    end
                end

                ACC_STORE: begin
                    if (mem_valid[3] && mem_ready[3])
                        acc_req_idx <= acc_req_idx + 5'd1;
                    if (mem_rsp_valid[3]) begin
                        if (acc_rsp_idx + 5'd1 == panel_cols) begin
                            acc_req_idx <= 5'd0;
                            acc_rsp_idx <= 5'd0;
                            io_second <= both_local && !io_second;
                            if (both_local && !io_second) state <= ACC_STORE;
                            else if (next_row < m_count) begin
                                row_idx <= next_row;
                                row_y_base <= row_y_base + (paired ? y_stride << 1 : y_stride);
                                row_x_base <= row_x_base + (paired ? x_stride << 1 : x_stride);
                                block_idx <= 3'd0;
                                if (d_first) state <= BLOCK_SETUP;
                                else state <= ACC_LOAD;
                            end else if (panel_base + 7'd16 < n_count) begin
                                logic [6:0] next_pbase, next_rem;
                                next_pbase = panel_base + 7'd16;
                                next_rem   = n_count - next_pbase;
                                panel_idx <= panel_idx + 2'd1;
                                panel_base <= next_pbase;
                                panel_cols <= (next_rem > 7'd16) ? 5'd16 : next_rem[4:0];
                                panel_w_base <= panel_w_base + w_words_per_panel[9:0];
                                row_idx <= 5'd0;
                                row_y_base <= 10'd0;
                                row_x_base <= 9'd0;
                                block_idx <= 3'd0;
                                if (d_first) state <= BLOCK_SETUP;
                                else state <= ACC_LOAD;
                            end else if (d_requant) begin
                                rq_sx_idx <= 6'd0;
                                rq_y_base <= 10'd0;
                                rq_x_base <= 9'd0;
                                rq_req_idx <= 6'd0;
                                rq_rsp_idx <= 6'd0;
                                state <= RQ_SCAN;
                            end else begin
                                done_status <= STATUS_DONE;
                                state <= RESULT;
                            end
                        end else begin
                            acc_rsp_idx <= acc_rsp_idx + 5'd1;
                        end
                    end
                end

                RQ_SCAN: begin
                    if (mem_valid[3] && mem_ready[3])
                        rq_req_idx <= rq_req_idx + 6'd1;
                    if (mem_rsp_valid[3]) begin
                        if (rq_rsp_idx == 6'd31) begin
                            rq_sx_sent <= 1'b0;
                            state <= RQ_SX_WRITE;
                        end else begin
                            rq_rsp_idx <= rq_rsp_idx + 6'd1;
                        end
                    end
                end

                RQ_SX_WRITE: begin
                    if (mem_valid[2] && mem_ready[2])
                        rq_sx_sent <= 1'b1;
                    if (mem_rsp_valid[2]) begin
                        rq_sx_sent <= 1'b0;
                        rq_word_idx <= 3'd0;
                        rq_sub_req <= 3'd0;
                        rq_sub_rsp <= 3'd0;
                        state <= RQ_QUANT;
                    end
                end

                RQ_QUANT: begin
                    if (mem_valid[3] && mem_ready[3])
                        rq_sub_req <= rq_sub_req + 3'd1;
                    if (mem_rsp_valid[3]) begin
                        if (rq_sub_rsp == 3'd3) begin
                            rq_x_sent <= 1'b0;
                            state <= RQ_X_WRITE;
                        end else begin
                            rq_sub_rsp <= rq_sub_rsp + 3'd1;
                        end
                    end
                end

                RQ_X_WRITE: begin
                    if (mem_valid[2] && mem_ready[2])
                        rq_x_sent <= 1'b1;
                    if (mem_rsp_valid[2]) begin
                        rq_x_sent <= 1'b0;
                        if (rq_word_idx < 3'd7) begin
                            rq_word_idx <= rq_word_idx + 3'd1;
                            rq_sub_req <= 3'd0;
                            rq_sub_rsp <= 3'd0;
                            state <= RQ_QUANT;
                        end else if (rq_sx_idx + 6'd1 < rq_total_blocks) begin
                            rq_sx_idx <= rq_sx_idx + 6'd1;
                            rq_y_base <= rq_y_base + 10'd32;
                            rq_x_base <= rq_x_base + 9'd8;
                            rq_req_idx <= 6'd0;
                            rq_rsp_idx <= 6'd0;
                            state <= RQ_SCAN;
                        end else begin
                            done_status <= STATUS_DONE;
                            state <= RESULT;
                        end
                    end
                end

                RESULT: begin
                    if (done_ready) state <= IDLE;
                end

                default: state <= IDLE;
            endcase
        end
    end

    // Datapath payload registers (reset-free; initialized explicitly before use)
    always_ff @(posedge clk_meta) begin
        if (state == IDLE && job_valid && job_ready)
            desc <= job_descriptor;

        if (state == FETCH_SX && bank2_meta) begin
            if (sx_second) sx_other <= mem_rdata[95:64];
            else sx_pair <= mem_rdata[95:64];
        end

        if (state == FETCH_SW && bank2_meta) begin
            sw_f16[sw_lane[3:0]] <= sw_high ? mem_rdata[95:80] : mem_rdata[79:64];
            if (!sw_high && (sw_lane + 5'd1 < panel_cols))
                sw_f16[sw_lane[3:0] + 4'd1] <= mem_rdata[95:80];
        end
    end

    always_ff @(posedge clk) begin
        // Requant payload registers
        if ((state == ACC_STORE && mem_rsp_valid[3] && (acc_rsp_idx + 5'd1 == panel_cols) &&
             !(both_local && !io_second) && !(next_row < m_count) && !(panel_base + 7'd16 < n_count) && d_requant) ||
            (state == RQ_X_WRITE && mem_rsp_valid[2] && (rq_word_idx == 3'd7) &&
             (rq_sx_idx + 6'd1 < rq_total_blocks))) begin
            rq_max_abs <= 31'd0;
        end else if (state == RQ_SCAN && mem_rsp_valid[3]) begin
            if (mem_rdata[126:96] > rq_max_abs)
                rq_max_abs <= mem_rdata[126:96];
        end

        if (state == RQ_SX_WRITE && mem_valid[2] && mem_ready[2]) begin
            rq_cfg_zero    <= ep_rq_is_zero;
            rq_cfg_max_exp <= ep_rq_max_exp_eff;
            rq_cfg_recip   <= ep_rq_recip_eff;
        end

        if (state == RQ_QUANT && mem_rsp_valid[3]) begin
            rq_x_pack[8*rq_sub_rsp[1:0] +: 8] <= ep_rq_q8_out;
        end
    end
endmodule

`default_nettype wire
