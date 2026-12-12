// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Profile-1 storage: four independent 1024x32 banks. Accepted operations produce
// a completion two rising edges later, including masked writes. SRAM contents
// are never reset. Reset flushes enables/responses before accepting fresh work.
module matmul_scratchpad (
`ifdef USE_POWER_PINS
    inout wire VDD,
    inout wire VSS,
`endif
    input wire clk,
    input wire rst_n,
    input wire [3:0] mem_valid,
    output wire [3:0] mem_ready,
    input wire [3:0] mem_write,
    input wire [39:0] mem_addr,
    input wire [127:0] mem_wdata,
    input wire [15:0] mem_wstrb,
    output wire [3:0] mem_rsp_valid,
    output wire [127:0] mem_rdata
);
    logic active;
`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) active <= 1'b0;
        else active <= 1'b1;
    end
    assign mem_ready = {4{rst_n && active}};

    for (genvar bank = 0; bank < 4; bank = bank + 1) begin : banks
        logic request_valid, request_write;
        logic [9:0] request_address;
        logic [31:0] request_data;
        logic [3:0] request_strobes;
        logic access_valid, access_write;
        logic response_valid;
        logic [31:0] response_data;
        logic [31:0] read_capture;
        logic macro_enable, macro_write;
        logic [9:0] macro_address;
        logic [31:0] macro_data;
        logic [3:0] macro_strobes;
        wire [31:0] bank_q;
        wire macro_selected = rst_n && macro_enable;

        // Preserve the already evaluated falling-edge launch convention for
        // this community SRAM. Functional simulation is not macro timing signoff.
        // The synchronous profile requires reset across at least three rising
        // edges. The default also cancels pulses between clock edges.
`ifdef SYNCHRONOUS_STATE_RESET
        always_ff @(negedge clk) begin
`else
        always_ff @(negedge clk or negedge rst_n) begin
`endif
            if (!rst_n) macro_enable <= 1'b0;
            else macro_enable <= request_valid;
        end
        always_ff @(negedge clk) begin
            macro_write <= request_write;
            macro_address <= request_address;
            macro_data <= request_data;
            macro_strobes <= request_strobes;
        end

`ifdef BEHAVIORAL_SRAM
        logic [31:0] memory [0:1023];
        logic [31:0] read_data;
        always_ff @(posedge clk) begin
            if (macro_selected) begin
                if (macro_write) begin
                    for (integer lane = 0; lane < 4; lane = lane + 1)
                        if (macro_strobes[lane])
                            memory[macro_address][lane*8 +: 8] <= macro_data[lane*8 +: 8];
                end else read_data <= memory[macro_address];
            end
        end
        assign bank_q = read_data;
`else
        for (genvar lane = 0; lane < 4; lane = lane + 1) begin : lanes
            wire enabled = macro_selected && (!macro_write || macro_strobes[lane]);
            gf180mcu_ocd_ip_sram__sram1024x8m8wm1 mem (
`ifdef USE_POWER_PINS
                .VDD(VDD), .VSS(VSS),
`endif
                .CLK(clk), .CEN(~enabled), .GWEN(~macro_write), .WEN(8'b0),
                .A(macro_address), .D(macro_data[lane*8 +: 8]), .Q(bank_q[lane*8 +: 8])
            );
        end
`endif

        // Capture halfway between SRAM access edges so an early next Q cannot
        // race the response register. Valid state makes reset data irrelevant.
        always_ff @(negedge clk) begin
            if (access_valid && !access_write) read_capture <= bank_q;
        end

`ifdef SYNCHRONOUS_STATE_RESET
        always_ff @(posedge clk) begin
`else
        always_ff @(posedge clk or negedge rst_n) begin
`endif
            if (!rst_n) begin
                request_valid <= 1'b0;
                request_write <= 1'b0;
                request_address <= 10'd0;
                request_data <= 32'd0;
                request_strobes <= 4'd0;
                access_valid <= 1'b0;
                access_write <= 1'b0;
                response_valid <= 1'b0;
                response_data <= 32'd0;
            end else begin
                request_valid <= mem_valid[bank] && mem_ready[bank];
                if (mem_valid[bank] && mem_ready[bank]) begin
                    request_write <= mem_write[bank];
                    request_address <= mem_addr[bank*10 +: 10];
                    request_data <= mem_wdata[bank*32 +: 32];
                    request_strobes <= mem_wstrb[bank*4 +: 4];
                end
                access_valid <= request_valid;
                access_write <= request_write;
                response_valid <= access_valid;
                if (access_valid) response_data <= access_write ? 32'd0 : read_capture;
            end
        end
        assign mem_rsp_valid[bank] = rst_n && response_valid;
        assign mem_rdata[bank*32 +: 32] = response_data;
    end
endmodule

`default_nettype wire
