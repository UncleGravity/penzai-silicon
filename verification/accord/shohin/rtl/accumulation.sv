// SPDX-License-Identifier: Apache-2.0
// Q2 unit products on two rows of 16 outputs. Two K32 groups add 64.
// Each previous FP32 output is an independent integer from 64 through 95.
module accumulation #(parameter bit first = 1)(input wire [159:0] initial_tags);
    reg clk = 0;
    always @($global_clock) clk <= !clk;
    reg [7:0] cycle = 0;
    wire rst_n = cycle >= 3;
    reg [159:0] tags;
    wire [255:0] job = {192'd0,16'd64,8'd16,8'd2,23'd1,first,8'd4};
    wire [3:0] req, wr;
    wire [39:0] addr;
    wire [127:0] data;
    wire [15:0] strobe;

    // Every request is accepted. Return data in order three clocks later.
    reg [3:0] r1=0, r2=0, r3=0;
    reg [39:0] a1, a2, a3;
    wire [31:0] meta = a3[29] ? 32'h3c003c00 : 32'h01010101;
    wire [31:0] prior = 32'h42800000 + {tags[a3[34:30]*5 +: 5],17'd0};
    wire done;
    wire [7:0] status;
    fp32_matmul_engine dut (
        .clk(clk), .rst_n(rst_n), .job_valid(cycle==4), .job_descriptor(job),
        .done_valid(done), .done_ready(1'b0), .done_status(status),
        .mem_valid(req), .mem_ready(4'hf), .mem_write(wr), .mem_addr(addr),
        .mem_wdata(data), .mem_wstrb(strobe), .mem_rsp_valid(r3),
        .mem_rdata({prior,meta,64'haaaaaaaaaaaaaaaa})
    );

    // Encoding 128 + tag uses one fewer fractional bit than 64 + tag.
    reg [5:0] reads = 0, writes = 0;
    wire [31:0] result = first ? 32'h42800000 :
                          32'h43000000 + {tags[writes[4:0]*5 +: 5],16'd0};
    always @(posedge clk) begin
        if (!rst_n) tags <= initial_tags;
        cycle <= cycle + 1;
        r1 <= rst_n ? req : 0; r2 <= r1; r3 <= r2;
        a1 <= addr; a2 <= a1; a3 <= a2;
        if (rst_n && req[3]) begin
            if (wr[3]) begin
                ordered: assert(writes < 32 && addr[39:30] == writes && strobe[15:12] == 15);
                sum: assert(data[127:96] == result);
                writes <= writes + 1;
            end else begin
                load: assert(!first && reads < 32 && addr[39:30] == reads && writes == 0);
                reads <= reads + 1;
            end
        end
        if (done) complete: assert(writes == 32 && reads == (first ? 0 : 32) && status == 1);
        if (cycle == 240) progress: assert(done);
    end
endmodule
