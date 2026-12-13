// SPDX-License-Identifier: Apache-2.0
// Start at a clean paired scaling boundary. Bank 3 may withhold its grant
// indefinitely, but must respond to accepted reads and writes after 3 clocks.
// Check stream ordering and overwrite safety. Arithmetic is tested separately.
module stream(input wire clk, input wire grant);
    wire [3:0] mem_valid, mem_write, state, sc_out_lane;
    wire [4:0] sc_in_lane, sc_out_cnt, acc_req_idx, acc_rsp_idx;
    localparam SCALE_RUN = 4'd7;
    reg active = 1;
    wire [6:0] busy;
    wire [3:0] lane[0:6];
    assign lane[6] = sc_out_lane;
    wire [4:0] index[0:7];
    assign index[7] = sc_out_cnt;
    for (genvar i=0; i<7; i++) begin
        assign index[i] = index[i+1] + busy[i];
        always @(posedge clk)
            if (active && state == SCALE_RUN && busy[i]) assert(lane[i] == index[i+1]);
    end
    wire [2:0] read_pipe;
    wire paired, scale_second, zero_prior, from_mem;
    wire sc_in_ready, sc_in_valid, sc_out_valid;
    wire fire = mem_valid[3] && grant;
    reg [2:0] accepted = 0, reads = 0;
    reg [4:0] requested = 0, returned = 0, written = 0;
    fp32_matmul_engine dut (
        .clk(clk), .rst_n(1'b1), .job_valid(1'b0), .job_descriptor(256'd0),
        .done_ready(1'b1), .mem_valid(mem_valid), .mem_write(mem_write),
        .mem_ready({grant,3'd0}), .mem_rsp_valid({accepted[2],3'd0}), .mem_rdata(128'd0),
        .lane0(lane[0]),
        .lane1(lane[1]),
        .lane2(lane[2]),
        .lane3(lane[3]),
        .lane4(lane[4]),
        .lane5(lane[5]),
        .busy(busy), .state(state), .paired(paired), .scale_second(scale_second),
        .zero_prior(zero_prior), .read_pipe(read_pipe), .from_mem(from_mem),
        .acc_req_idx(acc_req_idx), .acc_rsp_idx(acc_rsp_idx),
        .sc_in_lane(sc_in_lane), .sc_out_cnt(sc_out_cnt),
        .sc_in_ready(sc_in_ready), .sc_in_valid(sc_in_valid),
        .sc_out_valid(sc_out_valid), .sc_out_lane(sc_out_lane)
    );
    initial begin
        assume(state == SCALE_RUN && paired && !scale_second);
        assume(!busy && !read_pipe && !acc_req_idx && !acc_rsp_idx);
        assume(!sc_in_lane && !sc_out_cnt);
    end
    always @(posedge clk) if (active) begin
        accepted <= {accepted[1:0], fire};
        reads <= {reads[1:0], fire && !mem_write[3]};
        if (fire && mem_write[3]) written <= written + 1;
        if (fire && !mem_write[3]) requested <= requested + 1;
        if (reads[2]) returned <= returned + 1;
        if (state == SCALE_RUN) begin
            assert(paired && reads == read_pipe);
            assert(requested == acc_req_idx && requested <= (zero_prior ? 0 : 16));
            assert(sc_in_lane <= 16 && sc_out_cnt <= sc_in_lane);
            assert(sc_in_lane == index[0]);
            assert(requested == returned + reads[0] + reads[1] + reads[2]);
            assert(returned <= requested && acc_rsp_idx <= 3);
            assert((reads & ~accepted) == 0);
            if (!scale_second) begin
                assert(written == sc_out_cnt);
                assert(returned == acc_rsp_idx && requested <= 3);
                assert(requested <= sc_in_lane);
                if (reads != 0) assert(sc_in_lane <= 6);
                if (reads[2]) assert(returned < sc_in_lane);
                assert(!from_mem);
                assert((mem_valid[3] && mem_write[3]) == sc_out_valid);
            end else begin
                assert(written == 16 && !mem_write[3]);
                if (!zero_prior) begin
                    assert(returned == (sc_in_lane < acc_rsp_idx ? acc_rsp_idx : sc_in_lane));
                    if (reads[0]) assert(sc_in_lane + 2 >= acc_rsp_idx);
                    if (reads[1]) assert(sc_in_lane + 1 >= acc_rsp_idx);
                end
                if (reads[2]) assert(from_mem && sc_in_ready && sc_in_valid);
                if (from_mem && sc_in_valid) assert(reads[2] && returned == sc_in_lane);
                if (!zero_prior && !from_mem) assert(sc_in_lane < returned);
            end
        end else begin
            assert(!accepted && !busy && written == 16);
            assert(returned == ($past(zero_prior) ? 0 : 16));
            cover(!$past(zero_prior) && $past(acc_rsp_idx) == 3);
            cover(!$past(zero_prior) && $past(acc_rsp_idx) == 0);
            cover($past(zero_prior));
            active <= 0;
        end
    end
endmodule
