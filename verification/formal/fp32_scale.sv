// SPDX-License-Identifier: Apache-2.0
// One snapshot per K32. Prove issue and retirement across both rows, including
// an arbitrary cancellation. Loading prior sums is checked by test-engine.
module scale_order(input wire rst_n, start);
    reg clk = 0;
    always @($global_clock) clk <= !clk;
    wire [7:0] run_acc;
    wire [4:0] write_index;
    wire busy, fire, done, y_valid;
    wire [3:0] lane, out_lane;
    wire second_in, second_out, take;
    (* anyseq *) logic paired;
    (* anyseq *) logic [4:0] width;
    scale_accumulate dut (
        .clk(clk), .clk_fp(clk), .clk_snapshot(clk), .rst_n(rst_n),
        .start(start), .busy(busy), .fire(fire), .done(done),
        .paired(paired), .panel_cols(width), .reverse(1'b0), .clear_prior(1'b0),
        .y_base(10'd0), .y_stride(10'd0), .dots_a(336'd0), .dots_b(336'd0),
        .sx_a(16'd0), .sx_b(16'd0), .weights(256'd0),
        .y_ready(1'b0), .y_reply(1'b0), .y_data(32'd0), .y_valid(y_valid),
        .load_window(1'b0), .load_group(2'd0),
        .run_acc(run_acc), .write_index(write_index),
        .load(1'b0), .load_lane(4'd0), .load_data(32'd0),
        .second_io(1'b0), .read_lane(4'd0),
        .lane(lane), .out_lane(out_lane), .second_in(second_in), .second_out(second_out),
        .take(take)
    );
    reg started = 0, active;
    reg [5:0] issued, retired, count;
    reg [6:0] valid;
    always @(posedge clk) begin
        if (!started) assume(!rst_n);
        started <= 1;
        if (!rst_n) begin
            active <= 0;
            valid <= 0;
        end else begin
            assume(!start || !active);
            assert(busy == active);
            // Every issued result is either retired or in the scaler pipeline.
            if (active) begin
                assert(width > 0 && width <= 16 && (!paired || width == 16));
                assert(count == (paired ? 32 : width));
                assert(issued <= count && retired < count);
                assert(issued == retired + $countones(valid));
            end else assert(valid == 0);
            assert(!y_valid);
            assert(take == valid[6]);
            assert(done == (take && retired + 1 == count));
            if (start) begin
                assume(width > 0 && width <= 16 && (!paired || width == 16));
                active <= 1;
                count <= paired ? 32 : width;
                issued <= 0;
                retired <= 0;
            end
            if (active) begin
                assume(paired == $past(paired) && width == $past(width));
                assert(fire == (issued < count));
                if (fire) begin
                    assert({second_in,lane} == issued);
                    issued <= issued + 1;
                end
                if (take) begin
                    assert(run_acc == (8'b1 << retired[4:2]));
                    assert(write_index == retired);
                    assert({second_out,out_lane} == retired);
                    retired <= retired + 1;
                end
                if (done) active <= 0;
            end else assert(!fire);
            valid <= {valid[5:0], fire};
            cover(done && paired);
            cover(done && width == 1);
        end
    end
endmodule
