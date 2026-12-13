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
    input wire load,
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

    always_ff @(posedge clk_fp) begin
        if (load && second_io) partner[load_lane] <= load_data;
        else if (load) prior[load_lane] <= load_data;
        else if (spilling && reply) prior[buffered[3:0]] <= y_data;
        else if (RESIDENT && busy && take && second_out) partner[out_lane] <= result;
        else if (busy && take && !spilling) prior[out_lane] <= result;
    end
endmodule

`default_nettype wire
