// SPDX-License-Identifier: Apache-2.0
// Experimental K32 x 16-column integer kernel. One synchronous 32-bit read
// grant per clock, returned exactly three rising edges after acceptance.
// Address 0..63 is the packed W panel, 64+8*row..71+8*row the four-byte X words.
// q4=0 uses Q2_0, q4=1 uses Q4_0. Stream results in row-major order.
`default_nettype none
module tile_mac #(
    parameter integer MODE = 0 // 0 baseline, 1 alternate, 2 systolic, 3 wide, 4 mesh
)(
    input wire clk, rst_n, start, q4,
    input wire [2:0] rows,
    output wire idle,
    output wire req, input wire grant,
    output wire [6:0] addr,
    input wire [31:0] data,
    output wire dot_valid, input wire dot_ready,
    output wire signed [20:0] dot,
    output wire last
);
    localparam bit MESH = (MODE==2 || MODE==4);
    localparam integer R = MODE==0 ? 1 : MODE<3 ? 2 : 4;
    localparam integer PR = MESH ? R : MODE==3 ? 2 : 1;
    localparam integer C = MESH ? 8 : 16;
    localparam integer TAIL = MESH ? PR+C-2 : 0;
    localparam [1:0] IDLE=0, RUN=1, FLUSH=2, DRAIN=3;
    reg [1:0] state;
    reg fmt;
    reg [2:0] count;
    reg [5:0] out_idx;
    reg [3:0] tail;
    assign idle = state==IDLE;
    assign dot_valid = state==DRAIN;
    assign last = dot_valid && out_idx[5:4]==count[1:0]-2'd1 && (&out_idx[3:0]);
    wire launch = start && idle;

    // Issue the X words for four terms, followed by their 4/8 W words.
    // One future X group may be in flight. Four W credits prevent a
    // further group overwriting live X. FIFO includes in-flight reads.
    reg [3:0] grp;
    reg [2:0] xreq;
    reg [6:0] wreq, wgot;
    reg [4:0] k;
    reg slot, high;
    wire [6:0] consumed = fmt ? {1'b0,k,1'b0} : {2'b0,k};
    wire [6:0] needed = fmt ? 7'd2 : 7'd1;
    wire xturn = xreq < count;
    wire fire = state==RUN && (wgot-consumed >= needed);
    wire [3:0] tag = xturn ? {1'b1,grp[0],xreq[1:0]} : {2'b00,wreq[1:0]};
    wire [6:0] xaddr = {2'b10,xreq[1:0],grp[2:0]};
    assign addr = xturn ? xaddr : wreq;
    // A complete product retires within four clocks once fire is true,
    // even for two nonzero INT4 inputs. A read accepted on that first
    // edge replaces the old word at the fourth edge, after its last use.
    wire retiring = fire && wreq-consumed < (fmt ? 7'd6 : 7'd5);
    assign req = state==RUN && !grp[3] && (xturn || wreq-consumed < 7'd4 || retiring);
    wire accept = grant && req;
    reg [2:0] return_valid;
    reg [3:0] tag0,tag1,tag2;
    wire arriving = return_valid[2];
    always @(posedge clk) begin
        if (!rst_n || launch) return_valid <= 0;
        else return_valid <= {return_valid[1:0],accept};
        tag0 <= tag;
        tag1 <= tag0;
        tag2 <= tag1;
        if (launch) begin
            grp <= 0; xreq <= 0; wreq <= 0; wgot <= 0;
        end else begin
            if (accept && xturn) xreq <= xreq+1'b1;
            if (accept && !xturn) begin
                wreq <= wreq+1'b1;
                if ((&wreq[1:0]) && (!fmt || wreq[2])) begin
                    grp <= grp+1'b1;
                    xreq <= 0;
                end
            end
            if (arriving && !tag2[3]) wgot <= wgot+1'b1;
        end
    end
    wire [31:0] wmem [0:3];
    wire [31:0] xmem [0:2*R-1];
    for (genvar i=0; i<4; i=i+1) begin: wbuf
        local_word word_reg(clk, arriving && tag2==i, data, wmem[i]);
    end
    for (genvar i=0; i<2*R; i=i+1) begin: xbuf
        local_word word_reg(clk, arriving && tag2==4'(8+i%R+4*(i/R)), data, xmem[i]);
    end

    wire [31:0] wl = wmem[consumed[1:0]];
    wire [31:0] wh = wmem[{consumed[1],1'b1}];
    wire [63:0] packed_w = {wh,wl};
    wire [7:0] sample [0:R-1];
    for (genvar i=0; i<R; i=i+1) begin: xbyte
        wire [31:0] word_in = k[2] ? xmem[i+R] : xmem[i];
        assign sample[i] = word_in[8*k[1:0] +: 8];
    end
    wire [PR-1:0] nonzero;
    wire [9:0] x [0:PR-1];
    for (genvar i=0; i<PR; i=i+1) begin: rowin
        wire [7:0] a;
        if (PR==R) assign a = sample[i];
        else assign a = slot ? sample[PR+i] : sample[i];
        wire live = count > 3'(i + ((!MESH && slot) ? PR : 0));
        assign nonzero[i] = live && |a;
        assign x[i] = !live ? 10'd0 : high ? {a,2'b00} : {{2{a[7]}},a};
    end
    wire step_done = !fmt || high || !(|nonzero);
    wire end_k = step_done && (slot || (!MESH && count<=PR[2:0]));
    wire first = k==0 && !high;
    always @(posedge clk) begin
        if (!rst_n) begin state <= IDLE; out_idx <= 0; end
        else if (launch) begin
            state <= RUN; fmt <= q4; count <= rows;
            k <= 0; high <= 0; slot <= 0; out_idx <= 0;
        end else if (fire) begin
            high <= !step_done;
            if (step_done) slot <= !end_k;
            if (end_k) begin
                k <= k+1'b1;
                if (&k) begin
                    state <= MESH ? FLUSH : DRAIN;
                    tail <= TAIL[3:0];
                end
            end
        end else if (state==FLUSH) begin
            tail <= tail-1'b1;
            if (tail==1) state <= DRAIN;
        end else if (dot_valid && dot_ready) begin
            out_idx <= out_idx+1'b1;
            if (last) state <= IDLE;
        end
    end

    // The mesh injects two successive eight-column halves, retaining a
    // second sum per cell. This avoids replaying 128 or 192 bytes of operands.
    // Delay column c's weights by c clocks, then pass them south one hop.
    // Row r's activation enters r clocks late, moving east one hop per PE.
    wire [21*16*R-1:0] sums;
    wire [2:0] w [0:C-1][0:PR-1];
    for (genvar c=0; c<C; c=c+1) begin: col
        wire [3:0] nib;
        wire [1:0] pair;
        if (MESH) begin
            assign nib = slot ? wh[4*c +: 4] : wl[4*c +: 4];
            assign pair = slot ? wl[16+2*c +: 2] : wl[2*c +: 2];
        end else begin
            assign nib = packed_w[4*c +: 4];
            assign pair = wl[2*c +: 2];
        end
        // Offset binary to signed, then modified radix-4 Booth.
        wire [2:0] d = high ? {~nib[3],nib[2:1]} : {nib[1:0],1'b0};
        wire [2:0] code = fmt ? {(d!=0 && d!=7),d[2],(d==3 || d==4)}
                              : {!pair[0],!pair[1],1'b0};
        hop #(.N(3),.D(MESH ? c : 0)) skew(clk,code,w[c][0]);
        for (genvar r=1; r<PR; r=r+1) begin: south
            hop #(.N(3),.D(MESH ? 1 : 0)) link(clk,w[c][r-1],w[c][r]);
        end
    end
    for (genvar r=0; r<PR; r=r+1) begin: row
        wire [12:0] a [0:C-1];
        hop #(.N(13),.D(MESH ? r : 0)) skew(clk,{fire,slot,first,x[r]},a[0]);
        for (genvar c=1; c<C; c=c+1) begin: east
            hop #(.N(13),.D(MESH ? 1 : 0)) link(clk,a[c-1],a[c]);
        end
        for (genvar c=0; c<C; c=c+1) begin: pe
            wire signed [11:0] v = {{2{a[c][9]}},a[c][9:0]};
            wire signed [11:0] scaled = w[c][r][0] ? v <<< 1 : v;
            wire signed [11:0] add = w[c][r][2] ? (w[c][r][1] ? -scaled : scaled) : 12'sd0;
            wire valid = a[c][12] && (state==RUN || state==FLUSH);
            wire [20:0] sum0,sum1;
            wire signed [20:0] old = a[c][11] ? sum1 : sum0;
            wire signed [20:0] change = {{9{add[11]}},add};
            wire [20:0] next_sum = (a[c][10] ? 21'sd0 : old) + change;
            wire update = valid && (a[c][10] || (|add));
            local_word #(.N(21)) low(clk, update && !a[c][11], next_sum, sum0);
            assign sums[(16*r+c)*21 +: 21] = sum0;
            if (MODE!=0) begin: second
                local_word #(.N(21)) upper(clk, update && a[c][11], next_sum, sum1);
                assign sums[(16*r+c+(MESH ? 8 : 16*PR))*21 +: 21] = sum1;
            end else assign sum1 = sum0;
        end
    end
    assign dot = sums[21*out_idx +: 21];
endmodule

// The falling-edge clock enable is stable throughout the high phase.
// Only use for enables derived entirely from registered state.
module local_word #(parameter integer N=32)(
    input wire clk, en, input wire [N-1:0] d, output reg [N-1:0] q
);
    reg run;
    always @(negedge clk) run <= en;
    (* keep *) wire gated_clk;
    assign gated_clk = clk && run;
    always @(posedge gated_clk) if (en) q <= d;
endmodule

module hop #(parameter integer N=3, D=1)(
    input wire clk, input wire [N-1:0] d, output wire [N-1:0] q
);
    wire [N-1:0] stage [0:D];
    assign stage[0] = d;
    for (genvar j=0; j<D; j=j+1) begin: delay
        reg [N-1:0] payload;
        always @(posedge clk) payload <= stage[j];
        assign stage[j+1] = payload;
    end
    assign q = stage[D];
endmodule
`default_nettype wire
