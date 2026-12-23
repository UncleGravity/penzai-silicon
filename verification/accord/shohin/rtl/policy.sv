// SPDX-License-Identifier: Apache-2.0
// Independent SV baseline. Ports are ordered like the Lean functions.
module access_policy(input wire [31:0] addr, len, input wire busy, fault, bank,
                     output wire [7:0] status);
    wire [32:0] stop = {1'b0, addr} + {1'b0, len};
    wire [32:0] base = bank ? 0 : 4096;
    assign status = (addr[1:0] != 0 || len[1:0] != 0 || len == 0 || len > 4096) ? 8'h81 :
                    stop > 16384 ? 8'h82 :
                    fault ? 8'h84 :
                    busy && (addr < base || stop > base + 4096) ? 8'h85 : 8'h00;
endmodule

module run_policy(input wire [255:0] words, output wire bad);
    wire [7:0] rows = words[39:32], cols = words[47:40];
    wire [15:0] k = words[63:48];
    wire [15:0] panels = (cols + 16'd15) >> 4;
    wire [15:0] blocks = k >> 5;
    wire [15:0] units = panels * blocks;
    wire [2:0] fmt = words[11:9];
    assign bad = words[7:0] != 4 || words[31:18] != 0 || words[255:64] != 0 ||
                 fmt > 4 || words[13:12] == 3 || words[16:15] == 3 ||
                 rows == 0 || rows > 16 || cols == 0 || cols > 64 ||
                 k < 32 || k > 256 || k[4:0] != 0 ||
                 rows * blocks > 64 || (words[13:12] == 2 && cols * blocks > 256) ||
                 (fmt == 3 && units > 16) || (fmt == 4 && units > 8) ||
                 (words[17] && cols[4:0] != 0);
endmodule
