// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module fp32_bank2_phase(input wire rst_n);
    // One formal step per half-cycle. Both the SRAM controls and run_fp
    // are launched on falling edges, then used on the next rising edge.
    logic clk = 0;
    always @($global_clock) clk <= !clk;

    wire bank2_selected, bank2_write, fp_enable, compute_busy;
    wire [3:0] state;
    wire [4:0] requested;
    wire paired;
    wire [4:0] k;
    wire [1:0] byte_sel;
    wire [2:0] buffered, inflight;
    wire [3:0] sw_issued, sw_received, sw_words;
    wire sx_sent, request, access, response;
    fp32_matmul_endpoint dut (
        .clk(clk), .rst_n(rst_n),
        .h2c_data(32'd0), .h2c_valid(1'b0), .c2h_ready(1'b1),
        .bank2_selected(bank2_selected), .bank2_write(bank2_write),
        .fp_enable(fp_enable), .compute_busy(compute_busy),
        .\engine.paired (paired), .\engine.state (state), .\engine.mac_k (k),
        .\engine.x_byte_sel (byte_sel), .\engine.x_req_cnt (requested),
        .\engine.x_fcount (buffered), .\engine.x_inflight (inflight),
        .\engine.sx_req_sent (sx_sent), .\engine.sw_issued (sw_issued),
        .\engine.sw_received (sw_received), .\engine.sw_words (sw_words),
        .\scratchpad.banks[2].request_valid (request),
        .\scratchpad.banks[2].access_valid (access),
        .\scratchpad.banks[2].response_valid (response)
    );

    // Every byte lane has CEN low and GWEN high on a selected read.
    wire bank2_read = bank2_selected && !bank2_write;
    // Auxiliary assertions for induction, using fp32_matmul_engine.state_t.
    localparam IDLE = 0, FETCH_SX = 4, FETCH_SW = 5, MAC_RUN = 6;
    wire [2:0] pending = 3'd0 + request + access + response;
    logic started = 0;
    always @(posedge clk) begin
        if (!started) assume(!rst_n);
        started <= 1;
        assert(!(bank2_read && fp_enable));
        if (started) begin
            assert(compute_busy == (state != IDLE));
            if (state == FETCH_SX) assert(pending == sx_sent);
            if (state == FETCH_SX) assert({sw_received,sw_issued} == 0);
            if (state == FETCH_SW) begin
                assert(sw_issued <= sw_words);
                assert(sw_received <= sw_issued);
                assert({1'b0, pending} == sw_issued - sw_received);
            end
            if (state == FETCH_SX || state == FETCH_SW)
                assert({k, byte_sel, buffered, inflight, requested} == 0);
            if (state == MAC_RUN) begin
                assert(inflight == pending);
                assert(byte_sel == k[1:0]);
                assert(4'd0 + buffered + inflight <= 4);
                assert(requested <= (paired ? 16 : 8));
                // Paired jobs consume two complete X words on every fourth term.
                assert(requested == (paired ? {k[4:2],1'b0} : {1'b0,k[4:2]}) +
                       5'd0 + buffered + inflight);
            end
        end
        cover(started && state == FETCH_SW && pending == 3);
        cover(bank2_read && compute_busy);
        cover(bank2_read && !compute_busy);
        cover(started && rst_n && fp_enable && compute_busy);
        cover(started && state == MAC_RUN && paired && bank2_read);
    end
endmodule

`default_nettype wire
