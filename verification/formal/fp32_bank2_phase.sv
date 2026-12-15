// SPDX-License-Identifier: Apache-2.0
// Allow metadata and X reads during the previous tile group's FP work.
// Keep the single-bank current envelope and prove which accesses can overlap.
`default_nettype none
module fp32_bank2_phase(input wire rst_n);
    logic clk=0;
    always @($global_clock) clk <= !clk;
    wire core_rst_n, fp_enable, b2_write;
    wire [3:0] selected, state, mem_valid, mem_ready, comp_valid, comp_ready, comp_write;
    wire compute_busy, scaling, pending, job_fault, y_stream;
    fp32_matmul_endpoint dut(
        .clk(clk), .rst_n(rst_n),
        .h2c_data(32'd0), .h2c_valid(1'b0), .c2h_ready(1'b1),
        .core_rst_n(core_rst_n),
        .compute_busy(compute_busy),
        .mem_valid(mem_valid), .mem_ready(mem_ready),
        .comp_valid(comp_valid), .comp_ready(comp_ready), .comp_write(comp_write),
        .\engine.state (state),
        .\engine.scale.y_valid (y_stream),
        .\engine.scale_busy (scaling),
        .\engine.pending (pending),
        .\engine.job_fault (job_fault),
        .\engine.run_fp (fp_enable),
        .\scratchpad.banks[0].macro_selected (selected[0]),
        .\scratchpad.banks[1].macro_selected (selected[1]),
        .\scratchpad.banks[2].macro_selected (selected[2]),
        .\scratchpad.banks[3].macro_selected (selected[3]),
        .\scratchpad.banks[2].macro_write (b2_write)
    );
    // State encodings match fp32_matmul_engine.
    localparam IDLE=0, BLOCK_SETUP=3, FETCH_SX=4, FETCH_SW=5,
               MAC_RUN=6, SCALE_RUN=7, RESULT=14;
    wire launch = compute_busy && comp_valid[2] && comp_ready[2] && !comp_write[2];
    reg started=0;
    reg [3:0] prev_request;
    reg prev_mac, prev_meta, last_fall_rst_n;
    always @(negedge clk) last_fall_rst_n<=core_rst_n;
    always @(posedge clk) begin
        if (!started) assume(!rst_n);
        started<=1;
        prev_request<=mem_valid & mem_ready;
        prev_mac<=launch && state==MAC_RUN;
        prev_meta<=launch && (state==FETCH_SX || state==FETCH_SW);
        assert($onehot0(selected));
        if(started) begin
            assert(selected==(core_rst_n && last_fall_rst_n ? prev_request:4'b0));
            assert(compute_busy==(state!=IDLE));
            // Scaler can serve the previous block only in its active window.
            // Both rows stay in the accumulators during the scaling phase.
            assert(!y_stream);
            if (scaling || state==SCALE_RUN) begin
                assert(!selected[3]);
                assert(!comp_valid[3]);
            end
            if (scaling) assert(state>=BLOCK_SETUP && state<=SCALE_RUN && !job_fault);
            if (pending) assert(state==SCALE_RUN || (state==RESULT && job_fault));
            if (selected[2] && fp_enable) begin
                assert(!b2_write);
                assert(compute_busy);
                assert(prev_mac || prev_meta);
            end
        end
        cover(started && selected[2] && fp_enable && prev_meta);
        cover(started && selected[2] && fp_enable && prev_mac);
        cover(started && selected[2] && b2_write);
        cover(started && selected[2] && !compute_busy && !b2_write);
    end
endmodule
`default_nettype wire
