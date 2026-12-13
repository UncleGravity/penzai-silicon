// SPDX-License-Identifier: Apache-2.0
// A three-clock response pipeline per bank. The Python model supplies complete
// 16 KiB before/after images so even out-of-range writes are checked.
`timescale 1ns/1ps
module pipeline_engine_tb;
    bit clk, rst_n, job_valid, done_ready;
`ifdef CHECK_PAIR
    localparam int ABORTS = 7;
    bit force_pair;
`else
    localparam int ABORTS = 6;
`endif
    logic [255:0] job_descriptor;
    wire job_ready, done_valid;
    wire [7:0] done_status;
    wire [3:0] mem_valid, mem_write;
    wire [39:0] mem_addr;
    wire [127:0] mem_wdata;
    wire [15:0] mem_wstrb;
    wire [31:0] cycles_total, cycles_compute, cycles_wait;
    logic [3:0] mem_ready, granted_write;
    logic [3:0] pending[0:2];
    logic [2:0] x_tags;
    logic [127:0] reply[0:2];
    wire [3:0] mem_rsp_valid = pending[2];
    wire [127:0] mem_rdata = reply[2];
    wire [3:0] grant = mem_valid & mem_ready;
    logic [31:0] ram[0:4095], original[0:4095], oracle[0:4095];
    integer job, checks, denials, pairs, aborts;
    fp32_matmul_engine dut (.*);

`ifdef CHECK_EXACT
    wire rready, rdone;
    wire [7:0] rstatus;
    wire [3:0] rvalid, rwrite;
    wire [39:0] raddr;
    wire [127:0] rdata;
    wire [15:0] rstrb;
    wire [31:0] rtotal, rcompute, rwait;
    sync_engine golden (
        .job_ready(rready), .done_valid(rdone), .done_status(rstatus),
        .mem_valid(rvalid), .mem_write(rwrite), .mem_addr(raddr),
        .mem_wdata(rdata), .mem_wstrb(rstrb),
        .cycles_total(rtotal), .cycles_compute(rcompute), .cycles_wait(rwait), .*
    );
    always @(posedge clk) if (rst_n) begin
        if ({job_ready, done_valid, mem_valid, cycles_total, cycles_compute, cycles_wait}
                !== {rready, rdone, rvalid, rtotal, rcompute, rwait} ||
            (done_valid && done_status !== rstatus)) $fatal(1,"sync control mismatch job=%0d",job);
        for (int b=0; b<4; b++) if (mem_valid[b]) begin
            if (mem_write[b] !== rwrite[b] || mem_addr[b*10+:10] !== raddr[b*10+:10] ||
                (mem_write[b] && (mem_wstrb[b*4+:4] !== rstrb[b*4+:4] ||
                                 mem_wdata[b*32+:32] !== rdata[b*32+:32])))
                $fatal(1,"sync request mismatch job=%0d bank=%0d",job,b);
        end
    end
`endif

    task automatic tick;
        int offset;
        #1;
        offset = $urandom_range(3);
        mem_ready = 0;
        if (rst_n && $urandom_range(3) != 0) begin
            for (int n=0; n<4; n++)
                if (mem_valid[(offset+n)%4]) mem_ready = 4'b1 << ((offset+n)%4);
`ifdef CHECK_PAIR
            // Sometimes grant both, sometimes deny one half of the pair.
            if (|(mem_valid[1:0]) && mem_valid[2] && !(|(mem_write & mem_valid))
                && (force_pair || $urandom_range(1) == 1)) mem_ready = mem_valid & 4'b0111;
`endif
        end
        #16; clk=1; #23; clk=0;
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            for (int j=0; j<3; j++) pending[j] <= 0;
            x_tags <= 0;
        end else begin
            // Check the FIFO proof's environment in the complete engine.
            x_tags <= {x_tags[1:0], grant[2] && !mem_write[2] && !mem_addr[29]};
            if (dut.x_reply !== x_tags[2]) $fatal(1,"X or metadata response misrouted");
            if ((dut.x_reply || |pending[2][1:0]) && !dut.run_mac)
                $fatal(1,"operand payload clock closed on a reply");
            if (dut.clear_fifo && |(grant[2:0] | pending[0][2:0] | pending[1][2:0] | pending[2][2:0]))
                $fatal(1,"operand clear with outstanding request");
            if (|(mem_valid & ~mem_ready)) denials <= denials+1;
            if ($countones(grant)>1) pairs <= pairs+1;
            if (done_valid && |(mem_valid | pending[0] | pending[1] | pending[2]))
                $fatal(1,"completion before drain job=%0d",job);
            for (int j=2; j>0; j--) begin
                pending[j] <= pending[j-1];
                reply[j] <= reply[j-1];
            end
            pending[0] <= grant;
            granted_write <= grant & mem_write;
            for (int b=0; b<4; b++) if (grant[b]) begin
                int addr;
                addr = 1024*b + int'(mem_addr[b*10+:10]);
                reply[0][b*32+:32] <= mem_write[b] ? 0 : ram[addr];
                if (mem_write[b])
                    for (int k=0; k<4; k++) if (mem_wstrb[b*4+k])
                        ram[addr][k*8+:8] <= mem_wdata[b*32+k*8+:8];
            end
        end
    end

    task automatic reset;
        rst_n=0; job_valid=0; done_ready=0; repeat(4) tick();
        rst_n=1; tick();
        if (!job_ready || done_valid || mem_valid!=0) $fatal(1,"restart failed");
    endtask
    task automatic launch;
        for (int i=0;i<4096;i++) ram[i] = original[i];
        job_valid=1; tick(); job_valid=0;
        if (job_ready) $fatal(1,"missed job %0d",job);
    endtask
    task automatic verify_job(input integer fault, input bit count_words);
        integer watchdog;
        launch();
        watchdog=0;
        while (!done_valid && watchdog<100000) begin tick(); watchdog++; end
        repeat(3) begin
            if (!done_valid || done_status !== (fault!=0 ? 8'h84 : 8'h01) ||
                cycles_total !== cycles_compute+cycles_wait)
                $fatal(1,"job=%0d timeout/status=%h",job,done_status);
            tick();
        end
        if (fault==0) for (int i=0;i<4096;i++) begin
            if (ram[i]!==oracle[i]) $fatal(1,"job=%0d word=%0d got=%h want=%h",job,i,ram[i],oracle[i]);
            if (count_words) checks++;
        end
        done_ready=1; tick(); done_ready=0;
    endtask
    initial begin
        integer fd, jobs, fault, watchdog;
        logic [63:0] desc;
        fd=$fopen("vectors.txt","r");
        if (fd==0 || $fscanf(fd,"%d",jobs)!=1) $fatal(1,"no vectors");
        reset();
        for (job=0; job<jobs; job++) begin
            if ($fscanf(fd,"%h %d",desc,fault)!=2) $fatal(1,"bad descriptor");
            job_descriptor={192'd0,desc};
            for (int i=0;i<4096;i++) if ($fscanf(fd,"%h",original[i])!=1) $fatal(1,"bad image");
            if (fault==0) for (int i=0;i<4096;i++)
                if ($fscanf(fd,"%h",oracle[i])!=1) $fatal(1,"bad oracle");
            // Abort while SRAM requests are pending or across scaler handoff.
            // Reload the original SRAM and compare a full job after each abort.
            if (job==0) for (int mode=0; mode<ABORTS; mode++) begin
`ifdef CHECK_PAIR
                force_pair = mode==6;
`endif
                launch();
                watchdog=0;
                do begin
                    tick();
                    if (++watchdog>100000 || done_valid) $fatal(1,"missed abort %0d",mode);
                end while (!(mode==0 ? pending[0][3] :
                             mode==1 ? |pending[0][1:0] :
                             mode==2 ? granted_write[3] :
                             mode==6 ? $countones(pending[0])==2 : dut.scale_start));
                // Stop on the transfer edge and the first two cycles after.
                if (mode>=3 && mode<=5) repeat(mode-3) tick();
                reset(); aborts++;
                if (dut.scale_busy || dut.pending) $fatal(1,"stale scaler state");
`ifdef CHECK_PAIR
                force_pair = 0;
`endif
                verify_job(fault,0);
            end
            verify_job(fault,1);
            if (fault!=0) reset();
        end
        if (denials==0 || aborts!=ABORTS) $fatal(1,"missing coverage");
`ifdef CHECK_PAIR
        if (pairs==0) $fatal(1,"no concurrent requests");
`endif
        $display("PASS jobs=%0d checked_words=%0d denied_cycles=%0d paired=%0d aborts=%0d",jobs,checks,denials,pairs,aborts);
        $finish;
    end
endmodule
