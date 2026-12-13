// SPDX-License-Identifier: Apache-2.0
// Connect the tile's row-major stream to the release scaler. The 16-column
// panels here are full. Bubbles in the input leave the read index unchanged.
module check_scale #(parameter integer R=1)(
    input wire clk, rst_n, valid,
    input wire signed [20:0] dot,
    output reg [15:0] issued=0, received=0
);
    localparam integer AW=$clog2(16*R);
    wire [AW-1:0] rd=issued[AW-1:0], wr=received[AW-1:0];
    wire [31:0] result, prior;
    wire [3:0] lane;
    wire ready, produced, fault;
    reg [63:0] refs [0:511];
    string path;
    initial begin
        if (!$value$plusargs("oracle=%s",path)) $fatal(1,"missing scale data");
        $readmemh(path,refs);
    end
`ifdef PRIOR_GATES
    prior_bank bank(.clk(clk), .valid(produced), .rd(rd), .wr(wr), .result(result), .prior(prior));
`else
    prior_bank #(.ROWS(R)) bank(clk,produced,rd,wr,result,prior);
`endif
    fp32_block_scaler scaler(
        .clk(clk),.payload_clk(clk),.rst_n(rst_n),
        .in_valid(valid),.in_ready(ready),.in_lane(rd[3:0]),.in_dot(dot),
        .in_sx(refs[issued][63:48]),.in_sw(refs[issued][47:32]),
        .in_acc((issued%(128*R))<16*R ? 32'd0 : prior),
        .out_valid(produced),.out_ready(1'b1),.out_lane(lane),
        .out_acc(result),.out_fault(fault)
    );
    always @(posedge clk) begin
        if (valid) begin
            if (!ready) $fatal(1,"unexpected scale stall");
            issued<=issued+1;
        end
        if (produced) begin
            if (fault!==0 || lane!==wr[3:0] || result!==refs[received][31:0])
                $fatal(1,"scaled result %d got %h expected %h",received,result,refs[received][31:0]);
            received<=received+1;
        end
    end
endmodule
