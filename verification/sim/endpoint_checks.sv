// SPDX-License-Identifier: Apache-2.0
// Sample grants at the rising edge before state updates. Host traffic on the
// inactive weight bank counts towards STATS while a job is running.
module endpoint_checks (
    input wire clk, core_rst_n, compute_busy, pair_active,
    input wire eng_done_fire, mat_start_valid, eng_job_ready,
    input wire [3:0] mem_valid, mem_ready,
    input wire [3:0] comp_valid, comp_ready, comp_rsp_valid, host_bank_mask,
    input wire [31:0] sram_ops
);
    wire [3:0] grant = mem_valid & mem_ready;
    wire [3:0] compute = comp_valid & comp_ready;
    logic [31:0] expected;
    logic [3:0] pending[0:2];
    logic [2:0] host_pipe;
    bit simultaneous_reset, released;
    initial begin
        simultaneous_reset = 0;
        released = 0;
    end
    always @(posedge clk) begin
        if (!core_rst_n) begin
            if (released && compute_busy && |host_pipe && |(pending[0]|pending[1]|pending[2]))
                simultaneous_reset <= 1;
            released <= 0;
            host_pipe <= 0;
            expected <= 0;
            for (int j=0; j<3; j++) pending[j] <= 0;
        end else begin
            released <= 1;
            host_pipe <= {host_pipe[1:0], |(grant & host_bank_mask)};
            if (pair_active && !compute_busy) $fatal(1,"second row active while host owns SRAM");
            if (sram_ops !== expected) $fatal(1,"STATS sram_ops=%d expected=%d",sram_ops,expected);
            if (mat_start_valid && eng_job_ready) expected <= 0;
            else if (compute_busy && !eng_done_fire) expected <= expected + $countones(grant);
            if (|(compute & host_bank_mask) || |(grant & ~host_bank_mask & ~compute))
                $fatal(1,"SRAM ownership");
            pending[0] <= compute;
            pending[1] <= pending[0];
            pending[2] <= pending[1];
            if (pending[2] !== comp_rsp_valid) $fatal(1,"dropped or duplicated compute response");
            if (eng_done_fire && |(compute | pending[0] | pending[1] | pending[2]))
                $fatal(1,"returned ownership before drain");
            if ($countones(grant)>1) $fatal(1,"concurrent SRAM grant %b",grant);
        end
    end
    final $display("SIMULTANEOUS_RESET=%0d",simultaneous_reset);
endmodule

bind fp32_matmul_endpoint endpoint_checks checks (.pair_active(engine.pair_active), .*);
