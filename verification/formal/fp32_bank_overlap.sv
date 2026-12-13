// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Formal properties for the selected SRAM grant policy and
// disjoint host/compute bank isolation for fp32_bank_arbiter during concurrent
// ping-pong overlap.
module fp32_bank_overlap (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         host_enable,
    input  wire         compute_active,
    input  wire         active_wbank,

    input  wire         host_valid,
    input  wire         host_write,
    input  wire [31:0]  host_addr,
    input  wire [31:0]  host_wdata,
    input  wire [3:0]   host_wstrb,

    input  wire [3:0]   compute_valid,
    input  wire [3:0]   compute_write,
    input  wire [39:0]  compute_addr,
    input  wire [127:0] compute_wdata,
    input  wire [15:0]  compute_wstrb,

    input  wire [3:0]   mem_ready
);
    wire [3:0] host_bank_mask = compute_active
        ? (active_wbank ? 4'b0001 : 4'b0010)
        : 4'b1111;

    wire         host_ready, host_rsp_valid, host_rsp_error, host_idle;
    wire [31:0]  host_rdata;
    wire [3:0]   compute_ready, compute_rsp_valid;
    wire [127:0] compute_rdata;
    wire         compute_idle;

    wire [3:0]   mem_valid, mem_write;
    wire [39:0]  mem_addr;
    wire [127:0] mem_wdata;
    wire [15:0]  mem_wstrb;
    logic [3:0]  mem_rsp_valid;
    logic [127:0] mem_rdata;

    fp32_bank_arbiter #(.COMPUTE_COUNT_W(4)) dut (
        .clk(clk), .rst_n(rst_n),
        .host_enable(host_enable),
        .host_bank_mask(host_bank_mask),
        .compute_active(compute_active),
        .host_valid(host_valid), .host_ready(host_ready), .host_write(host_write),
        .host_addr(host_addr), .host_wdata(host_wdata), .host_wstrb(host_wstrb),
        .host_rsp_valid(host_rsp_valid), .host_rdata(host_rdata),
        .host_rsp_error(host_rsp_error), .host_idle(host_idle),
        .compute_valid(compute_valid), .compute_ready(compute_ready),
        .compute_write(compute_write), .compute_addr(compute_addr),
        .compute_wdata(compute_wdata), .compute_wstrb(compute_wstrb),
        .compute_rsp_valid(compute_rsp_valid), .compute_rdata(compute_rdata),
        .compute_idle(compute_idle),
        .mem_valid(mem_valid), .mem_ready(mem_ready), .mem_write(mem_write),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb),
        .mem_rsp_valid(mem_rsp_valid), .mem_rdata(mem_rdata)
    );

    // Same three rising-edge stages as matmul_scratchpad. Carry an independent
    // owner tag with each grant so changing the mask too early is observable.
    logic [3:0] request, access;
    logic [3:0] comp_request, comp_access, comp_response;
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            request <= 0;
            access <= 0;
            mem_rsp_valid <= 0;
            comp_request <= 0;
            comp_access <= 0;
            comp_response <= 0;
            mem_rdata <= 128'd0;
        end else begin
            request <= mem_valid & mem_ready;
            access <= request;
            mem_rsp_valid <= access;
            comp_request <= compute_ready & compute_valid;
            comp_access <= comp_request;
            comp_response <= comp_access;
            mem_rdata <= {4{32'hA5A5_5A5A}};
        end
    end

`ifdef FORMAL
    logic past_valid;
    initial past_valid = 1'b0;

    // Protocol environment assumptions matching fp32_matmul_endpoint handoffs:
    //   1. Start in reset.
    //   2. compute_active only rises when host_idle && !host_valid.
    //   3. compute_active only falls when compute_idle && compute_valid == 0.
    //   4. active_wbank only changes while !compute_active.
    always_ff @(posedge clk) begin
        past_valid <= 1'b1;
        if (!past_valid) begin
            assume(!rst_n);
        end
        if (past_valid && rst_n && $past(rst_n)) begin
            if (!$past(compute_active) && compute_active) begin
                assume($past(host_idle));
                assume(!$past(host_valid));
            end
            if ($past(compute_active) && !compute_active) begin
                assume($past(compute_idle));
                assume($past(compute_valid) == 4'd0);
            end
            if ($past(compute_active) && compute_active) begin
                assume(active_wbank == $past(active_wbank));
            end
        end

        // === SAFETY PROPERTIES ===
`ifdef PIPELINE_DUAL_READ
        assert($countones(mem_valid) <= 2);
        if ($countones(mem_valid) == 2) begin
            assert(compute_active);
            assert(mem_valid == (active_wbank ? 4'b0110 : 4'b0101));
            assert((mem_valid & mem_write) == 0);
            assert(compute_ready == mem_valid);
        end
        cover(mem_valid == 5);
        cover(mem_valid == 6);
`else
        assert($countones(mem_valid) <= 1);
`endif

        // P2: Disjoint ownership — compute NEVER gets a grant or response on a host-masked bank
        assert((compute_ready & host_bank_mask) == 4'd0);
        assert((compute_rsp_valid & host_bank_mask) == 4'd0);

        // P3: Host NEVER issues an SRAM request to a compute-owned bank
        if (rst_n && host_valid && host_ready && (host_addr[1:0] == 2'd0) && (host_addr < 32'd16384)) begin
            if (!host_bank_mask[host_addr[13:12]]) begin
                assert(mem_valid[host_addr[13:12]] == 1'b0 || compute_ready[host_addr[13:12]]);
            end
        end

        // P4: Mutual exclusion of host vs compute grant on the same cycle for the same bank
        if (rst_n && host_valid && host_ready && (host_addr[1:0] == 2'd0) &&
            (host_addr < 32'd16384) && host_bank_mask[host_addr[13:12]]) begin
            assert(mem_valid == (4'd1 << host_addr[13:12]));
            assert(compute_ready == 4'd0);
        end

        // P5: Reset forces zero memory activity
        if (!rst_n) begin
            assert(mem_valid == 4'd0);
            assert(compute_ready == 4'd0);
            assert(host_ready == 1'b0);
        end

`ifndef PROVE_COMBINATIONAL
        // P6: Every accepted compute transaction, including writes, has
        // exactly one response. No owner can change while it is in flight.
        if (past_valid && rst_n) begin
            assert(compute_rsp_valid == comp_response);
            assert(compute_idle == !(|{comp_request, comp_access, comp_response}));
            assert((request & ~host_bank_mask) == comp_request);
            assert((access & ~host_bank_mask) == comp_access);
            assert((mem_rsp_valid & ~host_bank_mask) == comp_response);
            cover(comp_request[3] && comp_access[3] && comp_response[3]);
            cover(comp_response[3] && host_valid && host_ready && (|(mem_valid & host_bank_mask)));
        end

`endif
        // === COVER PROPERTIES (prove concurrent ping-pong overlap is reachable!) ===
        cover(rst_n && compute_active && host_valid && (|compute_valid) && host_ready);
        cover(rst_n && compute_active && host_valid && (|compute_valid) && (|compute_ready));
        cover(rst_n && compute_active && host_rsp_valid && (|compute_rsp_valid));
    end
`endif
endmodule

`default_nettype wire
