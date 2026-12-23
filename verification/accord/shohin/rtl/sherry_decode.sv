// SPDX-License-Identifier: Apache-2.0
// One Sherry quartet in Q2 notation. First weight in the low two bits.
module sherry_decode(input wire [4:0] code, output wire [7:0] quartet);
    wire [3:0] signs = {1'b0, code[4:2]};
    for (genvar i = 0; i < 4; i++) begin
        wire [1:0] rank = i - (code[1:0] < i);
        assign quartet[i*2 +: 2] = (code[1:0] == i) ? 2'd1 : signs[rank] ? 2'd0 : 2'd2;
    end
endmodule
