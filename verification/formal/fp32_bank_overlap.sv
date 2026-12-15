// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Check the SRAM grant policy and host/compute ownership during bank swaps.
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

    // Internal accounting exposed by the proof script only.
    wire [3:0] compute_pending [0:3];
    wire [1:0] bank_tag [0:3];
    wire [1:0] read_pointer, write_pointer;
    wire [3:0] returned;
    wire [2:0] count;
    fp32_bank_arbiter dut (
        .\compute_pending[0] (compute_pending[0]), .\compute_pending[1] (compute_pending[1]),
        .\compute_pending[2] (compute_pending[2]), .\compute_pending[3] (compute_pending[3]),
        .\bank_tag[0] (bank_tag[0]), .\bank_tag[1] (bank_tag[1]),
        .\bank_tag[2] (bank_tag[2]), .\bank_tag[3] (bank_tag[3]),
        .read_pointer(read_pointer), .write_pointer(write_pointer), .count(count), .returned(returned),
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
    //   4. active_wbank is stable throughout an active interval.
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

        // At most one bank can receive a grant.
        assert($countones(mem_valid) <= 1);

        // Compute cannot receive a grant or response on a host bank.
        assert((compute_ready & host_bank_mask) == 4'd0);
        assert((compute_rsp_valid & host_bank_mask) == 4'd0);

        // An out-of-bank host access cannot create an SRAM request.
        if (rst_n && host_valid && host_ready && (host_addr[1:0] == 2'd0) && (host_addr < 32'd16384)) begin
            if (!host_bank_mask[host_addr[13:12]]) begin
                assert(mem_valid[host_addr[13:12]] == 1'b0 || compute_ready[host_addr[13:12]]);
            end
        end

        // An accepted host request has exclusive use of this clock.
        if (rst_n && host_valid && host_ready && (host_addr[1:0] == 2'd0) &&
            (host_addr < 32'd16384) && host_bank_mask[host_addr[13:12]]) begin
            assert(mem_valid == (4'd1 << host_addr[13:12]));
            assert(compute_ready == 4'd0);
        end

        // Reset prevents all new requests.
        if (!rst_n) begin
            assert(mem_valid == 4'd0);
            assert(compute_ready == 4'd0);
            assert(host_ready == 1'b0);
        end

        // Every accepted compute transaction, including writes, has
        // exactly one response. No owner can change while it is in flight.
        if (past_valid && rst_n) begin
            // Count all three pipeline stages independently. Every open host
            // queue slot and every compute credit must match a request in flight.
            assert(count <= 4);
            assert(write_pointer == 2'(read_pointer + count));
            for (int b = 0; b < 4; b++) begin
                int waiting;
                waiting = 0;
                for (int i = 0; i < 4; i++)
                    if (2'(i-read_pointer) < count && !returned[i] && bank_tag[i]==b)
                        waiting++;
                assert(compute_pending[b] == comp_request[b] + comp_access[b] + comp_response[b]);
                assert(waiting + compute_pending[b] == request[b] + access[b] + mem_rsp_valid[b]);
            end
            assert(compute_rsp_valid == comp_response);
            assert(compute_idle == !(|{comp_request, comp_access, comp_response}));
            assert((request & ~host_bank_mask) == comp_request);
            assert((access & ~host_bank_mask) == comp_access);
            assert((mem_rsp_valid & ~host_bank_mask) == comp_response);
            cover(comp_request[3] && comp_access[3] && comp_response[3]);
            cover(comp_response[3] && host_valid && host_ready && (|(mem_valid & host_bank_mask)));
        end

        // Reach both sides of the host/compute handoff.
        cover(rst_n && compute_active && host_valid && (|compute_valid) && host_ready);
        cover(rst_n && compute_active && host_valid && (|compute_valid) && (|compute_ready));
        cover(rst_n && compute_active && host_rsp_valid && (|compute_rsp_valid));
    end
`endif
endmodule

`default_nettype wire
