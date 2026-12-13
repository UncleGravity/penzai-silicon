// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb #(parameter integer MODE=0);
    localparam integer R = MODE==0 ? 1 : MODE<3 ? 2 : 4;
    reg clk=0, rst_n=0, start=0, q4=0, grant=1, dot_ready=1;
    reg [2:0] rows=1;
    wire idle, req, dot_valid, last;
    wire [6:0] addr;
    reg [31:0] data=0;
    wire signed [20:0] dot;
`ifdef MAPPED
    tile_mac dut (.*);
`else
    tile_mac #(.MODE(MODE)) dut (.*);
`endif

`ifdef CHECK_SCALE
    reg verify=0;
    wire [15:0] issued,received;
    check_scale #(.R(R)) scoreboard(clk,rst_n,verify && dot_valid && dot_ready,dot,issued,received);
`endif
    reg [31:0] mem [0:95];
    reg [31:0] d0=0,d1=0,d2=0;
    reg [2:0] response=0;
    integer weights, inputs;
    always @(posedge clk) begin
        response <= rst_n ? {response[1:0],req&&grant} : 0;
        if (rst_n && req && grant) begin
            if (addr >= 96 || (^addr)===1'bx) $fatal(1,"invalid address");
            if (addr[6]) inputs=inputs+1;
            else weights=weights+1;
            d0 <= mem[addr];
        end
        d1 <= d0;
        d2 <= d1;
    end

    task automatic tick;
        #17 clk=1;
        #23 clk=0;
        if (response[2]) data=d2;
    endtask

    integer x [0:3][0:31];
    integer w [0:31][0:15];
    integer expected [0:63];
    integer group_id, total_rows, f, out, fd, status, current_mode, live;
    string path, trace, csv_path;
    reg [31:0] a;
    reg [127:0] v;

    task automatic execute(input integer offset, input integer num,
                           input bit stall, input integer cancel);
        integer cycles, mac, n;
        reg [20:0] held;
        bit waiting;
        for (int i=0; i<96; i++) mem[i]=0;
        for (int r=0; r<num; r++) begin
            for (int j=0; j<32; j++) mem[64+8*r+j/4][(j%4)*8 +: 8]=x[offset+r][j];
            for (int c=0; c<16; c++) begin
                expected[r*16+c]=0;
                for (int j=0; j<32; j++)
                    expected[r*16+c]=expected[r*16+c]+x[offset+r][j]*w[j][c];
            end
        end
        for (int j=0; j<32; j++) begin
            for (int c=0; c<16; c++) begin
                if (f) mem[2*j+c/8][(c%8)*4 +: 4]=w[j][c]+8;
                else mem[j][c*2 +: 2]=w[j][c]+1;
            end
        end
        if (idle !== 1) $fatal(1,"not idle");
        rows=num;
        q4=f;
        start=1;
        weights=0;
        inputs=0;
        tick();
        start=0;
        n=0;
        cycles=1;
        mac=0;
        waiting=0;
        while (n<num*16 && (!cancel || cycles<cancel)) begin
            grant=!stall || ($urandom % 4 != 0);
            dot_ready=!stall || ($urandom % 3 != 0);
            if (cycles>600 || idle!==0) $fatal(1,"unexpected state %0d",cycles);
            if (waiting && (!dot_valid || dot!==held)) $fatal(1,"unstable result");
            waiting=dot_valid && !dot_ready;
            held=dot;
            if (dot_valid) begin
                if (!mac) mac=cycles;
                if ($signed(dot)!==expected[n] || last!==(n==num*16-1))
                    $fatal(1,"mode=%d group=%d fmt=%d offset=%d n=%d got=%d want=%d cycle=%d",
                           MODE,group_id,q4,offset,n,dot,expected[n],cycles);
                if (dot_ready) n=n+1;
            end
            tick();
            cycles=cycles+1;
        end
        grant=1;
        dot_ready=1;
        if (cancel) begin
            rst_n=0;
            tick();
            rst_n=1;
        end else begin
            if (!idle || weights!=(f?64:32) || inputs!=num*8 || response!=0)
                $fatal(1,"bad finish %d %d",weights,inputs);
            if (out) $fdisplay(out,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                group_id,offset,num,q4,cycles,mac,weights,inputs,cycles-mac);
        end
    endtask

    task automatic selftest;
        for (int t=0; t<32; t++) begin
            f=t%2;
            for (int j=0; j<32; j++) begin
                for (int r=0; r<4; r++) x[r][j]=t<2 ? -128 : t<4 ? 0 :
                    ($urandom%5==0 ? 0 : ($urandom%256)-128);
                for (int c=0; c<16; c++)
                    w[j][c]=t<2 ? (f ? -8 : -1) : f ? ($urandom%16)-8 : ($urandom%3)-1;
            end
            if (t==5 || t==8) execute(0,R,0,t==5 ? 22 : 5);
            execute(0,t<4 ? R : 1+((t/2)%R),1,0);
        end
    endtask

    initial begin
        out=0;
        repeat (16) tick();
        rst_n=1;
        group_id=0;
        if (!$value$plusargs("vectors=%s",path)) selftest();
        else begin
            // Warm every data word and sum before logging dynamic energy.
            f=1;
            for (int j=0; j<32; j++) begin
                for (int r=0; r<4; r++) x[r][j]=0;
                for (int c=0; c<16; c++) w[j][c]=0;
            end
            execute(0,R,0,0);
`ifdef CHECK_SCALE
            verify=1;
`endif
            fd=$fopen(path,"r");
            if (!$value$plusargs("csv=%s",csv_path)) $fatal(1,"missing CSV");
            out=$fopen(csv_path,"w");
            if (!fd || !out) $fatal(1,"cannot open vectors or CSV");
            $fdisplay(out,"group,offset,rows,q4,cycles,mac,weights,inputs,drain");
            if ($value$plusargs("vcd=%s",trace)) begin
                $dumpfile(trace);
`ifdef PRIOR_GATES
                $dumpvars(0,tb.scoreboard.bank);
`else
                $dumpvars(0,tb.dut);
`endif
            end
            status=$fscanf(fd,"%d %d %h %h",current_mode,live,a,v);
            while (status==4) begin
                f=current_mode;
                total_rows=live;
                if (f<0 || f>1 || live<1 || live>4) $fatal(1,"invalid vectors");
                for (int j=0; j<32; j++) begin
                    if (status!=4 || live!=total_rows || f!=current_mode) $fatal(1,"bad group");
                    for (int r=0; r<4; r++) x[r][j]=$signed(a[r*8 +: 8]);
                    for (int c=0; c<16; c++) w[j][c]=$signed(v[c*8 +: 8]);
                    status=$fscanf(fd,"%d %d %h %h",current_mode,live,a,v);
                end
                for (int r=0; r<total_rows; r=r+R)
                    execute(r,total_rows-r<R ? total_rows-r : R,0,0);
                group_id=group_id+1;
            end
            if (!group_id || !$feof(fd)) $fatal(1,"missing or malformed input");
`ifdef CHECK_SCALE
            repeat(8) tick();
            if (issued!==512 || received!==issued) $fatal(1,"incomplete scaler stream");
`endif
            $fclose(fd);
            $fclose(out);
        end
        $display("PASS mode=%0d groups=%0d",MODE,group_id);
        $finish;
    end
endmodule
