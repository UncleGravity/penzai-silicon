// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Unified 16-lane Profile-2 Rev 2 endpoint:
//   - V3-only framed CRC-32C transport (INFO, READ, WRITE, RUN, STATS, WAIT)
//   - Full-bank 4 KiB burst transfers (MAX_TRANSFER_BYTES = 4096)
//   - Non-blocking RUN with concurrent ping-pong host WRITE/READ into !active_wbank
//   - Strict 1-bank-per-clock round-robin arbiter across all 4 banks
//   - Zero-multiplier Radix-4 Modified Booth 5-format engine (Q1_0..Q8_0 -> FP32)
//   - Hardware telemetry counters (cycles_total, cycles_compute, cycles_wait, sram_ops)
module fp32_matmul_endpoint #(
    parameter integer MAX_TRANSFER_BYTES = 4096
) (
`ifdef USE_POWER_PINS
    inout wire VDD,
    inout wire VSS,
`endif
    input  wire        clk,
    input  wire        rst_n,
    input  wire [31:0] h2c_data,
    input  wire        h2c_valid,
    output wire        h2c_ready,
    output wire [7:0]  c2h_data,
    output wire        c2h_valid,
    input  wire        c2h_ready,
    output wire        irq,
    output wire        core_rst_n
);
    wire [31:0] rx_data;
    wire rx_valid, controller_ready, unused_link_idle;
    link_frontend frontend (
        .clk(clk), .rst_n(rst_n), .core_rst_n(core_rst_n),
        .h2c_data(h2c_data), .h2c_valid(h2c_valid), .h2c_ready(h2c_ready),
        .rx_data(rx_data), .rx_valid(rx_valid), .rx_ready(controller_ready),
        .rx_closed(unused_link_idle)
    );

    wire host_mem_valid, host_mem_ready, host_mem_write, host_mem_rsp_valid, unused_host_rsp_err;
    wire [31:0] host_mem_addr, host_mem_wdata, host_mem_rdata;
    wire job_start_valid, job_start_ready;
    wire [255:0] job_descriptor;

    logic compute_busy, compute_faulted, last_valid, active_wbank;
    logic [7:0]  last_done_status;
    logic [31:0] sram_ops;

    wire [31:0] cycles_total, cycles_compute, cycles_wait;

    fp32_memory_controller #(
        .CAPACITY_BYTES(32'd16384),
        .MAX_TRANSFER_BYTES(MAX_TRANSFER_BYTES)
    ) controller (
        .clk(clk), .rst_n(core_rst_n),
        .h2c_data(rx_data), .h2c_valid(rx_valid), .h2c_ready(controller_ready),
        .c2h_data(c2h_data), .c2h_valid(c2h_valid), .c2h_ready(c2h_ready), .irq(irq),
        .mem_valid(host_mem_valid), .mem_ready(host_mem_ready), .mem_write(host_mem_write),
        .mem_addr(host_mem_addr), .mem_wdata(host_mem_wdata),
        .mem_rsp_valid(host_mem_rsp_valid), .mem_rdata(host_mem_rdata),
        .job_start_valid(job_start_valid), .job_start_ready(job_start_ready),
        .job_descriptor(job_descriptor),
        .compute_busy(compute_busy), .compute_faulted(compute_faulted),
        .last_valid(last_valid), .active_wbank(active_wbank),
        .last_done_status(last_done_status),
        .cycles_total(cycles_total), .cycles_compute(cycles_compute),
        .cycles_wait(cycles_wait), .sram_ops(sram_ops)
    );

    wire host_idle, compute_idle;
    wire eng_job_ready, eng_done_valid;
    wire [7:0]   eng_done_status;
    wire [3:0]   comp_valid, comp_ready, comp_write, comp_rsp_valid;
    wire [39:0]  comp_addr;
    wire [127:0] comp_wdata, comp_rdata;
    wire [15:0]  comp_wstrb;

    wire [3:0]   mem_valid /* verilator public_flat_rd */;
    wire [3:0]   mem_ready /* verilator public_flat_rd */;
    wire [3:0]   mem_write, mem_rsp_valid;
    wire [39:0]  mem_addr;
    wire [127:0] mem_wdata, mem_rdata;
    wire [15:0]  mem_wstrb;

    // Launch compute once any prior host bank ops have drained; no link_idle barrier
    // needed because link_frontend safely buffers pipelined host commands.
    wire mat_start_valid = job_start_valid && !compute_busy && !compute_faulted &&
                           host_idle && !host_mem_valid;
    assign job_start_ready = mat_start_valid && eng_job_ready;

    // Auto-retire engine completion once all compute bank transactions have drained.
    wire eng_done_fire = core_rst_n && compute_busy && eng_done_valid &&
                         compute_idle && (comp_valid == 4'd0);

    // While compute runs, host owns strictly !active_wbank; when idle, host owns all 4 banks.
    wire [3:0] host_bank_mask = compute_busy
        ? (active_wbank ? 4'b0001 : 4'b0010)
        : 4'b1111;

    wire _unused_ep = &{1'b0, unused_link_idle, unused_host_rsp_err};

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge core_rst_n) begin
`endif
        if (!core_rst_n) begin
            compute_busy     <= 1'b0;
            compute_faulted  <= 1'b0;
            last_valid       <= 1'b0;
            active_wbank     <= 1'b0;
            last_done_status <= 8'h01; // DONE
            sram_ops         <= 32'd0;
        end else begin
            if (mat_start_valid && eng_job_ready) begin
                compute_busy <= 1'b1;
                active_wbank <= job_descriptor[14];
                sram_ops     <= 32'd0;
            end else if (eng_done_fire) begin
                compute_busy     <= 1'b0;
                last_valid       <= 1'b1;
                last_done_status <= eng_done_status;
                if (eng_done_status == 8'h84)
                    compute_faulted <= 1'b1;
            end else if (compute_busy && (|(mem_valid & mem_ready))) begin
                sram_ops <= sram_ops + 32'd1;
            end
        end
    end

    fp32_matmul_engine engine (
        .clk(clk), .rst_n(core_rst_n),
        .job_valid(mat_start_valid), .job_ready(eng_job_ready),
        .job_descriptor(job_descriptor),
        .done_valid(eng_done_valid), .done_ready(eng_done_fire),
        .done_status(eng_done_status),
        .mem_valid(comp_valid), .mem_ready(comp_ready), .mem_write(comp_write),
        .mem_addr(comp_addr), .mem_wdata(comp_wdata), .mem_wstrb(comp_wstrb),
        .mem_rsp_valid(comp_rsp_valid), .mem_rdata(comp_rdata),
        .cycles_total(cycles_total), .cycles_compute(cycles_compute), .cycles_wait(cycles_wait)
    );

    fp32_bank_arbiter #(.COMPUTE_COUNT_W(4)) banks (
        .clk(clk), .rst_n(core_rst_n),
        .host_enable(1'b1), .host_bank_mask(host_bank_mask), .compute_active(compute_busy),
        .host_valid(host_mem_valid), .host_ready(host_mem_ready), .host_write(host_mem_write),
        .host_addr(host_mem_addr), .host_wdata(host_mem_wdata), .host_wstrb(4'hf),
        .host_rsp_valid(host_mem_rsp_valid), .host_rdata(host_mem_rdata),
        .host_rsp_error(unused_host_rsp_err), .host_idle(host_idle),
        .compute_valid(comp_valid), .compute_ready(comp_ready), .compute_write(comp_write),
        .compute_addr(comp_addr), .compute_wdata(comp_wdata), .compute_wstrb(comp_wstrb),
        .compute_rsp_valid(comp_rsp_valid), .compute_rdata(comp_rdata), .compute_idle(compute_idle),
        .mem_valid(mem_valid), .mem_ready(mem_ready), .mem_write(mem_write), .mem_addr(mem_addr),
        .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rsp_valid(mem_rsp_valid), .mem_rdata(mem_rdata)
    );

    matmul_scratchpad scratchpad (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VSS(VSS),
`endif
        .clk(clk), .rst_n(core_rst_n),
        .mem_valid(mem_valid), .mem_ready(mem_ready), .mem_write(mem_write), .mem_addr(mem_addr),
        .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rsp_valid(mem_rsp_valid), .mem_rdata(mem_rdata)
    );
endmodule

`default_nettype wire
