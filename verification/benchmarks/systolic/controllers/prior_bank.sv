// SPDX-License-Identifier: Apache-2.0
// Separate cost of keeping one, two or four rows of FP32 running sums local.
// Writing the next row never requires a read-modify-write of a packed word.
`default_nettype none
module prior_bank #(parameter integer ROWS=1, parameter integer AW=$clog2(16*ROWS))(
    input wire clk, valid,
    input wire [AW-1:0] rd, wr,
    input wire [31:0] result,
    output wire [31:0] prior
);
    wire [31:0] words [0:16*ROWS-1];
    for (genvar i=0; i<16*ROWS; i=i+1) begin: lane
        local_word store(clk,valid && wr==i,result,words[i]);
    end
    assign prior=words[rd];
endmodule
`default_nettype wire
