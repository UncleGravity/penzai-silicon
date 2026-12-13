// SPDX-License-Identifier: Apache-2.0
// Sample grants at the rising edge before state updates. Host traffic on the
// inactive weight bank counts towards STATS while a job is running.
module endpoint_checks (
    input wire clk, core_rst_n, compute_busy, active_wbank,
    input wire eng_done_fire, mat_start_valid, eng_job_ready,
    input wire [3:0] mem_valid, mem_ready, mem_write,
    input wire [3:0] comp_valid, comp_ready, comp_rsp_valid, host_bank_mask,
    input wire [31:0] sram_ops
`ifdef CHECK_EXACT
    ,input wire rst_n, h2c_valid, h2c_ready, c2h_valid, c2h_ready, irq,
    input wire [31:0] h2c_data,
    input wire [7:0] c2h_data
`endif
);
    wire [3:0] grant = mem_valid & mem_ready;
    wire [3:0] compute = comp_valid & comp_ready;
    logic [31:0] expected;
    logic [3:0] pending[0:2];
    logic [2:0] host_pipe;
    integer pairs, simultaneous_resets;
    logic [1:0] weight_banks;
    always @(posedge clk) begin
        if (!core_rst_n) begin
            if (compute_busy && |host_pipe && |(pending[0]|pending[1]|pending[2]))
                simultaneous_resets <= simultaneous_resets+1;
            host_pipe <= 0;
            expected <= 0;
            for (int j=0; j<3; j++) pending[j] <= 0;
        end else begin
            host_pipe <= {host_pipe[1:0], |(grant & host_bank_mask)};
            if (sram_ops !== expected) $fatal(1,"STATS sram_ops=%d expected=%d",sram_ops,expected);
            if (mat_start_valid && eng_job_ready) expected <= 0;
            else if (compute_busy && !eng_done_fire) expected <= expected + $countones(grant);
            if (|(compute & host_bank_mask) || |(grant & ~host_bank_mask & ~compute))
                $fatal(1,"SRAM ownership");
            pending[0] <= compute;
            pending[1] <= pending[0];
            pending[2] <= pending[1];
            if (pending[2] !== comp_rsp_valid) $fatal(1,"dropped or duplicated compute response");
            if (eng_done_fire && |grant) $display("HOST_GRANT_AT_RETIRE=%b",grant);
            if (eng_done_fire && |(compute | pending[0] | pending[1] | pending[2]))
                $fatal(1,"returned ownership before drain");
            if ($countones(grant)>1) begin
`ifdef CHECK_PAIR
                if (grant!=compute || !compute_busy || grant!=(active_wbank ? 4'b0110 : 4'b0101)
                        || |(mem_write & grant)) $fatal(1,"illegal dual grant %b",grant);
                pairs <= pairs+1;
                weight_banks[active_wbank] <= 1;
`else
                $fatal(1,"concurrent SRAM grant %b",grant);
`endif
            end
        end
    end
    final $display("SIMULTANEOUS_RESETS=%0d",simultaneous_resets);
`ifdef CHECK_PAIR
    final begin
        if (pairs==0) $fatal(1,"no dual grants");
        $display("PASS concurrent reads=%0d active banks=%b",pairs,weight_banks);
    end
`endif
`ifdef CHECK_EXACT
    wire ready, valid, interrupt, reset_n;
    wire [7:0] data;
    sync_endpoint golden(
        .h2c_ready(ready), .c2h_valid(valid), .c2h_data(data),
        .irq(interrupt), .core_rst_n(reset_n), .*
    );
    always @(posedge clk) begin
        if ({core_rst_n,h2c_ready,c2h_valid,irq} !== {reset_n,ready,valid,interrupt} ||
            (c2h_valid && c2h_data !== data)) $fatal(1,"cycle mismatch on host link");
        if (core_rst_n && (grant !== (golden.mem_valid & golden.mem_ready) ||
            sram_ops !== golden.sram_ops || compute_busy !== golden.compute_busy))
            $fatal(1,"cycle mismatch on host or engine grants");
    end
`endif
endmodule

bind fp32_matmul_endpoint endpoint_checks checks (.*);
