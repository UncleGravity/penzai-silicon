// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Strict 1-bank-per-clock round-robin SRAM arbiter for Profile-2 Rev 2.
// Partitioned bank ownership via host_bank_mask[3:0]:
//   - Banks with host_bank_mask[b] == 1 belong exclusively to the host port.
//   - Banks with host_bank_mask[b] == 0 belong exclusively to the compute port
//     when compute_active == 1.
//   - All 4 banks share ONE round-robin 1-bank/clk selector, so at most one
//     SRAM bank (4 × 1024x8 macros) is ever enabled on any rising clock edge
//     ($countones(mem_valid) <= 1), even during concurrent ping-pong overlap.
module fp32_bank_arbiter #(
    parameter integer COMPUTE_COUNT_W = 4
) (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         host_enable,
    input  wire [3:0]   host_bank_mask,
    input  wire         compute_active,

    input  wire         host_valid,
    output wire         host_ready,
    input  wire         host_write,
    input  wire [31:0]  host_addr,
    input  wire [31:0]  host_wdata,
    input  wire [3:0]   host_wstrb,
    output wire         host_rsp_valid,
    output wire [31:0]  host_rdata,
    output wire         host_rsp_error,
    output wire         host_idle,

    input  wire [3:0]   compute_valid,
    output wire [3:0]   compute_ready,
    input  wire [3:0]   compute_write,
    input  wire [39:0]  compute_addr,
    input  wire [127:0] compute_wdata,
    input  wire [15:0]  compute_wstrb,
    output wire [3:0]   compute_rsp_valid,
    output wire [127:0] compute_rdata,
    output wire         compute_idle,

    output logic [3:0]   mem_valid,
    input  wire  [3:0]   mem_ready,
    output logic [3:0]   mem_write,
    output logic [39:0]  mem_addr,
    output logic [127:0] mem_wdata,
    output logic [15:0]  mem_wstrb,
    input  wire  [3:0]   mem_rsp_valid,
    input  wire  [127:0] mem_rdata
);
    logic [1:0] read_pointer, write_pointer;
    logic [2:0] count;
    logic [1:0] bank_tag [0:3];
    logic [31:0] response_data [0:3];
    logic [3:0] returned, response_error;
    logic [COMPUTE_COUNT_W-1:0] compute_pending [0:3];
    logic [1:0] rr_ptr;

    wire [3:0] bank_empty, issue_allowed;
    wire [3:0] comp_rsp_int;
    for (genvar bank = 0; bank < 4; bank = bank + 1) begin : credits
        assign comp_rsp_int[bank] = rst_n && compute_active && !host_bank_mask[bank] && mem_rsp_valid[bank];
        assign bank_empty[bank]   = (compute_pending[bank] == '0);
        assign issue_allowed[bank] = !(&compute_pending[bank]) || comp_rsp_int[bank];
    end

    wire [1:0] host_bank = host_addr[13:12];
    wire address_ok = (host_addr[1:0] == 2'd0) && (host_addr < 32'd16384) && host_bank_mask[host_bank];
    wire retiring = rst_n && (count != 3'd0) && returned[read_pointer];
    wire space_available = (count < 3'd4) || retiring;

    // Disjoint per-bank eligibility masks: host_elig & comp_elig == 4'b0000 always!
    wire host_sram_req = rst_n && host_enable && host_valid && space_available && address_ok;
    wire [3:0] host_elig = {
        host_sram_req && (host_bank == 2'd3) && mem_ready[3],
        host_sram_req && (host_bank == 2'd2) && mem_ready[2],
        host_sram_req && (host_bank == 2'd1) && mem_ready[1],
        host_sram_req && (host_bank == 2'd0) && mem_ready[0]
    };
    wire [3:0] comp_elig = {4{rst_n && compute_active}} & (~host_bank_mask) &
                           compute_valid & issue_allowed & mem_ready;
    wire [3:0] total_elig = host_elig | comp_elig;

    // Single 4-bank round-robin selector -> strictly <= 1 bank enabled per clock
    logic [3:0] rr_grant;
    logic [1:0] rr_bank;
    always_comb begin
        rr_grant = 4'd0;
        rr_bank  = rr_ptr;
        for (integer off = 0; off < 4; off = off + 1) begin
            logic [1:0] cand;
            cand = rr_ptr + 2'(off);
            if (rr_grant == 4'd0 && total_elig[cand]) begin
                rr_grant[cand] = 1'b1;
                rr_bank = cand;
            end
        end
    end

    wire host_sram_grant = |(rr_grant & host_elig);
    assign host_ready = rst_n && host_enable && space_available &&
                        (address_ok ? host_sram_grant : 1'b1);
    wire host_accept = host_valid && host_ready;

    wire [3:0] compute_ready_int = rr_grant & comp_elig;
    wire [3:0] compute_accept    = compute_valid & compute_ready_int;

    assign host_idle         = (count == 3'd0);
    assign compute_idle      = &bank_empty;
    assign host_rsp_valid    = retiring;
    assign host_rdata        = response_data[read_pointer];
    assign host_rsp_error    = response_error[read_pointer];
    assign compute_ready     = compute_ready_int;
    assign compute_rsp_valid = comp_rsp_int;
    assign compute_rdata     = mem_rdata;

    always_comb begin
        mem_valid = rr_grant;
        mem_write = 4'd0;
        mem_addr  = 40'd0;
        mem_wdata = 128'd0;
        mem_wstrb = 16'd0;
        for (integer bank = 0; bank < 4; bank = bank + 1) begin
            if (host_bank_mask[bank]) begin
                mem_write[bank]            = host_write;
                mem_addr[bank*10 +: 10]    = host_addr[11:2];
                mem_wdata[bank*32 +: 32]   = host_wdata;
                mem_wstrb[bank*4 +: 4]     = host_wstrb;
            end else begin
                mem_write[bank]            = compute_write[bank];
                mem_addr[bank*10 +: 10]    = compute_addr[bank*10 +: 10];
                mem_wdata[bank*32 +: 32]   = compute_wdata[bank*32 +: 32];
                mem_wstrb[bank*4 +: 4]     = compute_wstrb[bank*4 +: 4];
            end
        end
    end

    // Match incoming host responses to the oldest unreturned host queue slot on that bank
    logic [3:0] match_valid;
    logic [1:0] match_slot [0:3];
    always_comb begin
        match_valid = 4'd0;
        for (integer bank = 0; bank < 4; bank = bank + 1) begin
            match_slot[bank] = 2'd0;
            for (integer offset = 0; offset < 4; offset = offset + 1) begin
                if (!match_valid[bank] && offset < int'(count) &&
                    !returned[2'(read_pointer + 2'(offset))] &&
                    bank_tag[2'(read_pointer + 2'(offset))] == 2'(bank)) begin
                    match_valid[bank] = 1'b1;
                    match_slot[bank] = 2'(read_pointer + 2'(offset));
                end
            end
        end
    end

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            read_pointer <= 2'd0;
            write_pointer <= 2'd0;
            count <= 3'd0;
            rr_ptr <= 2'd0;
            returned <= 4'd0;
            response_error <= 4'd0;
            for (integer bank = 0; bank < 4; bank = bank + 1)
                compute_pending[bank] <= '0;
            for (integer slot = 0; slot < 4; slot = slot + 1) begin
                bank_tag[slot] <= 2'd0;
                response_data[slot] <= 32'd0;
            end
        end else begin
            case ({host_accept, retiring})
                2'b10: count <= count + 3'd1;
                2'b01: count <= count - 3'd1;
                default: begin end
            endcase
            if (retiring) begin
                returned[read_pointer] <= 1'b0;
                read_pointer <= read_pointer + 2'd1;
            end
            for (integer bank = 0; bank < 4; bank = bank + 1) begin
                if (host_bank_mask[bank] && mem_rsp_valid[bank] && match_valid[bank]) begin
                    returned[match_slot[bank]] <= 1'b1;
                    response_data[match_slot[bank]] <= mem_rdata[bank*32 +: 32];
                    response_error[match_slot[bank]] <= 1'b0;
                end
            end
            if (host_accept) begin
                bank_tag[write_pointer] <= host_bank;
                returned[write_pointer] <= !address_ok;
                response_error[write_pointer] <= !address_ok;
                response_data[write_pointer] <= 32'd0;
                write_pointer <= write_pointer + 2'd1;
            end
            if (|rr_grant) begin
                rr_ptr <= rr_bank + 2'd1;
            end
            for (integer bank = 0; bank < 4; bank = bank + 1) begin
                if (compute_active) begin
                    case ({compute_accept[bank], comp_rsp_int[bank]})
                        2'b10: compute_pending[bank] <= compute_pending[bank] + 1'b1;
                        2'b01: compute_pending[bank] <= compute_pending[bank] - 1'b1;
                        default: begin end
                    endcase
                end
            end
        end
    end
endmodule

`default_nettype wire
