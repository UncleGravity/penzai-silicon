// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Unified 16-lane FP32 block-scaled matrix engine (Profile 2 Rev 3, Op = 4).
// Implements docs/spec/fp32-block-matmul.md bit-exact to model/fp32_matmul.py:
//   - Single operation BLOCK_SCALE_FP32 (Op = 4), M in 1..16, N in 1..64, K in 32..256 (step 32)
//   - 5 weight formats on one multiplier-free Radix-4 Modified Booth 16-lane datapath:
//       0=Q1_0 (1b), 1=Q2_0 (2b), 2=SHERRY34 (5b/quartet), 3=Q4_0 (4b), 4=Q8_0 (8b)
//   - Zero-activation Booth slice skip + per-lane accumulator gating
//   - Scale groups: K64 (0), K128 (1), K32 (2) from Bank 2 (Sw @ 0x2800, Sx @ 0x2A00)
//   - 16 multiplier-free 21-bit shift-add accumulators + 1 shared 7-stage FP32 scaler
//   - Optional streaming epilogue: desc[16:15]=act_mode (0=none, 1=ReLU, 2=SiLU),
//     desc[17]=requant_to_bank2 (K32 INT8 X + FP16 Sx written directly from Bank 3 -> Bank 2)
//   - In-place FP32 accumulators & final outputs in Bank 3 (0x3000..0x3FFF, up to 1024 outputs)
//   - Credit-reserved 4-entry X/W FIFOs: 100% lossless under 1-bank/clk arbiter stalls
//   - Payload registers omit reset to keep cold-start switching minimal.
// Experimental revision. Alternate two input rows on the same Booth digits.
// OVERLAP=1 keeps the existing FP registers and streams the other row via Bank 3.
// OVERLAP=0 is the matched control with a second resident 16-word vector.
module fp32_matmul_engine #(
    parameter bit OVERLAP = 1'b1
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
    logic mac_second, scale_second, io_second, sx_second;
    wire spill = OVERLAP && paired;
    wire local_pair = !OVERLAP && paired;
    wire scale_row = paired && (scale_second ^ (OVERLAP && block_idx[0]));
    wire zero_prior = d_first && block_idx == 0;

    // Bank 3 load/store counters
    logic [4:0] acc_req_idx, acc_rsp_idx;
    // Scale fetch state
    logic       sx_req_sent;
    logic [3:0] sw_issued, sw_received;  // At most nine aligned words for 16 lanes.
    logic [31:0] sx_pair, sx_other;
    logic [15:0] sw_f16 [0:15];

    // 16-lane resident FP32 accumulators & 21-bit signed K32 dot registers (no reset on payload)
    logic [31:0]        acc_fp32 [0:15];
    logic [31:0]        other_fp32 [0:15];
    logic signed [20:0] dot_acc [0:15], dot_other [0:15];

    // Credit-reserved 4-entry FIFOs for W words (Bank 0/1) and X words (Bank 2)
    logic [31:0] w_fifo [0:3];
    logic [1:0]  w_fhead, w_ftail;
    logic [2:0]  w_fcount, w_inflight;
    logic [7:0]  w_req_cnt;

    logic [31:0] x_fifo [0:3];
    logic [1:0]  x_fhead, x_ftail;
    logic [2:0]  x_fcount, x_inflight;
    logic [4:0]  x_req_cnt;
    logic [1:0]  x_byte_sel;

    logic [4:0]  mac_k;

    // Scaler & Epilogue control counters
    logic [4:0]  sc_in_lane, sc_out_cnt;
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

    // Only registered phase/reset signals select clocks. The falling edge
    // gives the enable a full low phase to settle. Preserve all write enables.
    // Only the unpacker needs a clock during reset. Its sampled reset opens
    // the MAC branch by the second rising edge. Keep raw reset off the gates.
`ifdef FP32_PHASE_GATES
    logic run_mac, run_meta, run_fp, reset_sample;
    always_ff @(posedge clk) reset_sample <= !rst_n;
    always_ff @(negedge clk) begin
        run_mac  <= reset_sample || state == BLOCK_SETUP || state == MAC_RUN;
        run_meta <= state == IDLE || state == FETCH_SX || state == FETCH_SW;
        run_fp   <= state == VALIDATE || state == ACC_LOAD ||
                    state == SCALE_RUN || state == ACT_RUN || state == ACC_STORE;
    end
    (* keep *) wire clk_mac;
    (* keep *) wire clk_meta;
    (* keep *) wire clk_fp;
    assign clk_mac  = clk & run_mac;
    assign clk_meta = clk & run_meta;
    assign clk_fp   = clk & run_fp;
`else
    wire clk_mac = clk, clk_meta = clk, clk_fp = clk;
`endif

    // Unpacker instance (5 formats + Radix-4 Modified Booth recoder + zero-X skip)
    wire [31:0] x_word_a = x_fifo[x_fhead];
    wire [31:0] x_word_b = x_fifo[x_fhead+2'd1];
    wire [7:0] x_a = x_word_a[8*x_byte_sel +: 8];
    wire [7:0] x_b = x_word_b[8*x_byte_sel +: 8];
    // An all-zero pair needs just one step. If only one row is nonzero
    // its slices can use consecutive clocks, including Q4 and Q8.
    wire both_live = paired && |x_a && |x_b;
    wire mac_row = paired && (mac_second || !(|x_a));
    wire [7:0] x_cur_byte = mac_row ? x_b : x_a;
    wire x_zero = !(|x_cur_byte);
    wire        unpack_clear = (state == BLOCK_SETUP);
    wire        unpack_w_valid = (state == MAC_RUN) && (w_fcount != 3'd0);
    wire        unpack_w_ready;
    wire        unpack_row_valid;
    wire [15:0] unpack_w_nz, unpack_w_neg, unpack_w_two;
    wire [1:0]  unpack_w_shift;
    wire        unpack_last_slice;
    wire mac_fire = state == MAC_RUN && (x_fcount >= (paired ? 2 : 1)) && unpack_row_valid;
    wire slice_done = mac_fire && (!both_live || mac_second);

    fp32_weight_unpack unpacker (
        .clk(clk_mac), .rst_n(rst_n), .clear(unpack_clear), .wformat(d_wformat),
        .skip_slices(x_zero),
        .word_valid(unpack_w_valid), .word_ready(unpack_w_ready), .word_data(w_fifo[w_fhead]),
        .row_valid(unpack_row_valid), .row_ready(slice_done),
        .w_nz(unpack_w_nz), .w_neg(unpack_w_neg), .w_two(unpack_w_two),
        .w_shift(unpack_w_shift), .w_last_slice(unpack_last_slice)
    );

    wire sx_high = (row_idx[0] && num_blocks[0]) ^ block_idx[0];
    wire sx_other_high = sx_high ^ num_blocks[0];
    wire [15:0] sx_a = sx_high ? sx_pair[31:16] : sx_pair[15:0];
    wire [15:0] sx_b = sx_other_high ? sx_other[31:16] : sx_other[15:0];
    wire [15:0] sx_f16 = scale_row ? sx_b : sx_a;

    // Process the resident row first and write results directly to Bank 3.
    // The other row ends up resident, so reverse order at every K32 boundary.
    // Use the first three free port slots to prefetch up to three old words.
    // The scratchpad always returns an accepted grant three clocks later.
    // Any missed grants just shorten the prefix, leaving bubbles in row two.
    wire spilling = state == SCALE_RUN && spill && !scale_second;
    wire fetching = state == SCALE_RUN && spill && !zero_prior;
    wire prefix = fetching && !scale_second && sc_in_lane < 3;
    wire stream_read = fetching && scale_second && acc_req_idx < panel_cols;
    logic [2:0] read_pipe;
    wire scale_reply = mem_rsp_valid[3] && read_pipe[2];
    wire from_mem = fetching && scale_second && sc_in_lane >= acc_rsp_idx;
    wire [31:0] resident = local_pair && scale_second ?
                            other_fp32[sc_in_lane[3:0]] : acc_fp32[sc_in_lane[3:0]];
    wire [31:0] sc_prior = zero_prior ? 32'd0 : from_mem ? mem_rdata[127:96] : resident;
    wire sc_in_valid = state == SCALE_RUN && sc_in_lane < panel_cols &&
                       (!from_mem || scale_reply);
    wire sc_ready = !spilling || mem_ready[3];
    wire        sc_in_ready;
    wire        sc_out_valid;
    wire [3:0]  sc_out_lane;
    wire [31:0] sc_out_acc;
    wire        sc_out_fault;

    fp32_block_scaler scaler (
        .clk(clk), .payload_clk(clk_fp), .rst_n(rst_n),
        .in_valid(sc_in_valid), .in_ready(sc_in_ready),
        .in_lane(sc_in_lane[3:0]),
        .in_dot(scale_row ? dot_other[sc_in_lane[3:0]] : dot_acc[sc_in_lane[3:0]]),
        .in_sx(sx_f16),
        .in_sw(sw_f16[sc_in_lane[3:0]]),
        .in_acc(sc_prior),
        .out_valid(sc_out_valid), .out_ready(sc_ready),
        .out_lane(sc_out_lane), .out_acc(sc_out_acc), .out_fault(sc_out_fault)
    );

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

    fp32_epilogue epilogue (
        .clk(clk), .rst_n(rst_n),
        .act_in_valid(ep_act_in_valid), .act_mode(d_act),
        .act_in_lane(ep_in_lane[3:0]), .act_in_data(acc_fp32[ep_in_lane[3:0]]),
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

    // Shared Radix-4 Booth shift-add partial terms computed ONCE for all 16 lanes:
    //   x_base15 = sign_extend(x) << (2 * unpack_w_shift)  in [-8192, +8128]
    //   x_pos1 / x_neg1 / x_pos2 / x_neg2                  in [-16384, +16384]
    wire signed [14:0] x_base15 = $signed({{7{x_cur_byte[7]}}, x_cur_byte}) <<< {unpack_w_shift, 1'b0};
    wire signed [15:0] x_pos1   = {x_base15[14], x_base15};
    wire signed [15:0] x_neg1   = -x_pos1;
    wire signed [15:0] x_pos2   = {x_base15, 1'b0};
    wire signed [15:0] x_neg2   = -x_pos2;

    // Memory request generation
    wire w_can_req = (state == MAC_RUN) && (w_req_cnt < w_words_per_block) &&
                     (({1'b0, w_fcount} + {1'b0, w_inflight}) < 4'd4);
    wire x_can_req = (state == MAC_RUN) && (x_req_cnt < (paired ? 5'd16 : 5'd8)) &&
                     (({1'b0, x_fcount} + {1'b0, x_inflight}) < 4'd4);

    wire [9:0] w_req_addr = panel_w_base + ({2'd0, w_words_per_block} * {7'd0, block_idx}) + {2'd0, w_req_cnt};
    wire [9:0] x_req_addr = {1'b0, row_x_base} + {4'd0, block_idx, 3'd0} +
        (paired ? {7'd0,x_req_cnt[3:1]} : {7'd0,x_req_cnt[2:0]}) +
        ((paired && x_req_cnt[0]) ? {1'b0,x_stride} : 10'd0);
    wire [9:0] y_base = row_y_base + {3'd0,panel_base};
    wire [9:0] y_req_addr = y_base + (io_second ? y_stride : 10'd0) + {5'd0,acc_req_idx};
    wire [9:0] y_stream_addr = y_base + (block_idx[0] ? 10'd0 : y_stride) + {5'd0,acc_req_idx};
    wire [9:0] y_spill_addr = y_base + (block_idx[0] ? y_stride : 10'd0) + {6'd0,sc_out_lane};

    assign job_ready  = rst_n && (state == IDLE);
    assign done_valid = rst_n && (state == RESULT);

    always_comb begin
        mem_valid = 4'd0;
        mem_write = 4'd0;
        mem_addr  = 40'd0;
        mem_wdata = 128'd0;
        mem_wstrb = 16'd0;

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
            MAC_RUN: begin
                if (w_can_req) begin
                    if (d_wbank) begin
                        mem_valid[1] = 1'b1;
                        mem_addr[19:10] = w_req_addr;
                    end else begin
                        mem_valid[0] = 1'b1;
                        mem_addr[9:0] = w_req_addr;
                    end
                end
                if (x_can_req) begin
                    mem_valid[2] = 1'b1;
                    mem_addr[29:20] = x_req_addr;
                end
            end
            SCALE_RUN: begin
                if (spilling && sc_out_valid) begin
                    mem_valid[3] = 1'b1;
                    mem_write[3] = 1'b1;
                    mem_addr[39:30] = y_spill_addr;
                    mem_wdata[127:96] = sc_out_acc;
                    mem_wstrb[15:12] = 4'hf;
                end else if (prefix || stream_read) begin
                    mem_valid[3] = 1'b1;
                    mem_addr[39:30] = y_stream_addr;
                end
            end
            ACC_STORE: begin
                if (acc_req_idx < panel_cols) begin
                    mem_valid[3] = 1'b1;
                    mem_write[3] = 1'b1;
                    mem_addr[39:30] = y_req_addr;
                    mem_wdata[127:96] = local_pair && io_second ? other_fp32[acc_req_idx[3:0]] : acc_fp32[acc_req_idx[3:0]];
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

    wire w_bank_acc = d_wbank ? (mem_valid[1] && mem_ready[1]) : (mem_valid[0] && mem_ready[0]);
    wire w_bank_rsp = d_wbank ? mem_rsp_valid[1] : mem_rsp_valid[0];
    wire [31:0] w_bank_rdata = d_wbank ? mem_rdata[63:32] : mem_rdata[31:0];
    wire x_bank_acc = (state == MAC_RUN) && mem_valid[2] && mem_ready[2];
    wire x_bank_rsp = (state == MAC_RUN) && mem_rsp_valid[2];
    wire x_fifo_pop = slice_done && unpack_last_slice && (x_byte_sel == 2'd3);
    wire w_fifo_pop = unpack_w_valid && unpack_w_ready;

    wire _unused_engine = &{1'b0, sx_address[0], d_n_m1[7:6], d_n_m1[3:0], panel_idx, w_words_per_panel[10], ACT_RELU, ACT_SILU};

    // Control FSM (synchronous/async reset on control FFs only)
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            state <= IDLE;
            scale_second <= 0; mac_second <= 0;
            sx_second <= 0; io_second <= 0; read_pipe <= 0;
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
            w_fhead <= 2'd0; w_ftail <= 2'd0; w_fcount <= 3'd0; w_inflight <= 3'd0; w_req_cnt <= 8'd0;
            x_fhead <= 2'd0; x_ftail <= 2'd0; x_fcount <= 3'd0; x_inflight <= 3'd0; x_req_cnt <= 5'd0;
            x_byte_sel <= 2'd0;
            mac_k <= 5'd0;
            sc_in_lane <= 5'd0;
            sc_out_cnt <= 5'd0;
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
            read_pipe <= {read_pipe[1:0], state == SCALE_RUN && mem_valid[3] && mem_ready[3] && !mem_write[3]};
            if (state != IDLE && state != RESULT) begin
                cycles_total <= cycles_total + 32'd1;
                if (mac_fire || (sc_in_valid && sc_in_ready) || ep_act_in_valid) cycles_compute <= cycles_compute + 32'd1;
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
                            io_second <= local_pair && !io_second;
                            if (!local_pair || io_second) state <= BLOCK_SETUP;
                        end else begin
                            acc_rsp_idx <= acc_rsp_idx + 5'd1;
                        end
                    end
                end

                BLOCK_SETUP: begin
                    sx_req_sent <= 1'b0;
                    sw_issued <= 4'd0;
                    sw_received <= 4'd0;
                    w_fhead <= 2'd0; w_ftail <= 2'd0; w_fcount <= 3'd0; w_inflight <= 3'd0; w_req_cnt <= 8'd0;
                    x_fhead <= 2'd0; x_ftail <= 2'd0; x_fcount <= 3'd0; x_inflight <= 3'd0; x_req_cnt <= 5'd0;
                    x_byte_sel <= 2'd0;
                    mac_k <= 5'd0;
                    sc_in_lane <= 5'd0;
                    sc_out_cnt <= 5'd0;
                    acc_req_idx <= 0;
                    acc_rsp_idx <= 0;
                    mac_second <= 0;
                    scale_second <= 0;
                    sx_second <= paired && sx_high;
                    if (!sx_high || (paired && !sx_other_high)) state <= FETCH_SX;
                    else if (reuse_sw) state <= MAC_RUN;
                    else state <= FETCH_SW;
                end

                FETCH_SX: begin
                    if (mem_valid[2] && mem_ready[2]) sx_req_sent <= 1'b1;
                    if (mem_rsp_valid[2]) begin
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
                    if (mem_rsp_valid[2]) begin
                        sw_received <= sw_received + 4'd1;
                        if (sw_received + 4'd1 == sw_words) state <= MAC_RUN;
                    end
                end

                MAC_RUN: begin
                    // W request/response/FIFO bookkeeping
                    if (w_bank_acc) w_req_cnt <= w_req_cnt + 8'd1;
                    case ({w_bank_acc, w_bank_rsp})
                        2'b10: w_inflight <= w_inflight + 3'd1;
                        2'b01: w_inflight <= w_inflight - 3'd1;
                        default: begin end
                    endcase
                    if (w_bank_rsp) w_ftail <= w_ftail + 2'd1;
                    if (w_fifo_pop) w_fhead <= w_fhead + 2'd1;
                    case ({w_bank_rsp, w_fifo_pop})
                        2'b10: w_fcount <= w_fcount + 3'd1;
                        2'b01: w_fcount <= w_fcount - 3'd1;
                        default: begin end
                    endcase

                    // X request/response/FIFO bookkeeping
                    if (x_bank_acc) x_req_cnt <= x_req_cnt + 5'd1;
                    case ({x_bank_acc, x_bank_rsp})
                        2'b10: x_inflight <= x_inflight + 3'd1;
                        2'b01: x_inflight <= x_inflight - 3'd1;
                        default: begin end
                    endcase
                    if (x_bank_rsp) x_ftail <= x_ftail + 2'd1;
                    if (x_fifo_pop) x_fhead <= x_fhead + (paired ? 2'd2 : 2'd1);
                    x_fcount <= x_fcount + {2'b0,x_bank_rsp} -
                                (x_fifo_pop ? (paired ? 3'd2 : 3'd1) : 3'd0);
                    if (mac_fire) mac_second <= !slice_done;
                    if (slice_done && unpack_last_slice) begin
                        x_byte_sel <= x_byte_sel + 2'd1;
                        if (mac_k == 5'd31) begin
                            sc_in_lane <= 5'd0;
                            sc_out_cnt <= 5'd0;
                            state <= SCALE_RUN;
                        end else begin
                            mac_k <= mac_k + 5'd1;
                        end
                    end
                end

                SCALE_RUN: begin
                    if (sc_in_valid && sc_in_ready)
                        sc_in_lane <= sc_in_lane + 5'd1;
                    if (mem_valid[3] && mem_ready[3] && !mem_write[3])
                        acc_req_idx <= acc_req_idx + 5'd1;
                    if (!scale_second && scale_reply) acc_rsp_idx <= acc_rsp_idx + 5'd1;
                    if (sc_out_valid && sc_ready) begin
                        if (sc_out_fault) job_fault <= 1'b1;
                        if (sc_out_cnt + 5'd1 == panel_cols) begin
                            if (paired && !scale_second) begin
                                scale_second <= 1;
                                sc_in_lane <= 0;
                                sc_out_cnt <= 0;
                            end else if (job_fault || sc_out_fault) begin
                                done_status <= STATUS_FAULT;
                                state <= RESULT;
                            end else if ({1'b0, block_idx} + 4'd1 < num_blocks) begin
                                block_idx <= block_idx + 3'd1;
                                state <= BLOCK_SETUP;
                            end else if (d_act != ACT_NONE) begin
                                ep_in_lane <= 5'd0;
                                ep_out_cnt <= 5'd0;
                                state <= ACT_RUN;
                            end else begin
                                io_second <= spill && !block_idx[0];
                                acc_req_idx <= 5'd0;
                                acc_rsp_idx <= 5'd0;
                                state <= ACC_STORE;
                            end
                        end else begin
                            sc_out_cnt <= sc_out_cnt + 5'd1;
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
                            io_second <= local_pair && !io_second;
                            if (local_pair && !io_second) begin
                                state <= ACC_STORE;
                            end else if (next_row < m_count) begin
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

        if (state == FETCH_SX && mem_rsp_valid[2]) begin
            if (sx_second) sx_other <= mem_rdata[95:64];
            else sx_pair <= mem_rdata[95:64];
        end

        if (state == FETCH_SW && mem_rsp_valid[2]) begin
            sw_f16[sw_lane[3:0]] <= sw_high ? mem_rdata[95:80] : mem_rdata[79:64];
            if (!sw_high && (sw_lane + 5'd1 < panel_cols))
                sw_f16[sw_lane[3:0] + 4'd1] <= mem_rdata[95:80];
        end
    end

    always_ff @(posedge clk_fp) begin
        if (state == ACC_LOAD && mem_rsp_valid[3]) begin
            if (local_pair && io_second) other_fp32[acc_rsp_idx[3:0]] <= mem_rdata[127:96];
            else acc_fp32[acc_rsp_idx[3:0]] <= mem_rdata[127:96];
        end else if (spilling && scale_reply) begin
            acc_fp32[acc_rsp_idx[3:0]] <= mem_rdata[127:96];
        end else if (state == SCALE_RUN && sc_out_valid && !spilling) begin
            if (local_pair && scale_second) other_fp32[sc_out_lane] <= sc_out_acc;
            else acc_fp32[sc_out_lane] <= sc_out_acc;
        end else if (state == ACT_RUN && ep_act_out_valid) begin
            acc_fp32[ep_act_out_lane] <= ep_act_out_data;
        end
    end

    always_ff @(posedge clk_mac) begin
        if (state == BLOCK_SETUP) begin
            for (integer l = 0; l < 16; l = l + 1) begin
                dot_acc[l] <= 21'sd0;
                dot_other[l] <= 21'sd0;
            end
        end else if (mac_fire && !x_zero) begin
            for (integer l = 0; l < 16; l = l + 1) begin
                if (unpack_w_nz[l]) begin
                    logic signed [15:0] lane_term;
                    logic signed [20:0] next_dot;
                    case ({unpack_w_two[l], unpack_w_neg[l]})
                        2'b00: lane_term = x_pos1;
                        2'b01: lane_term = x_neg1;
                        2'b10: lane_term = x_pos2;
                        default: lane_term = x_neg2;
                    endcase
                    next_dot = (mac_row ? dot_other[l] : dot_acc[l]) + {{5{lane_term[15]}}, lane_term};
                    if (mac_row) dot_other[l] <= next_dot;
                    else dot_acc[l] <= next_dot;
                end
            end
        end

        if (state == MAC_RUN && w_bank_rsp) w_fifo[w_ftail] <= w_bank_rdata;
        if (state == MAC_RUN && x_bank_rsp) x_fifo[x_ftail] <= mem_rdata[95:64];
    end

    always_ff @(posedge clk) begin
        // Requant payload registers
        if ((state == ACC_STORE && mem_rsp_valid[3] && (acc_rsp_idx + 5'd1 == panel_cols) &&
             !(local_pair && !io_second) && !(next_row < m_count) && !(panel_base + 7'd16 < n_count) && d_requant) ||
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
