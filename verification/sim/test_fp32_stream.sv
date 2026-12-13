// SPDX-License-Identifier: Apache-2.0
// One bank per cycle, with exactly three clocks from acceptance to response.
// Deny individual Bank 3 slots, including each subset of the prefetch window.
`timescale 1ns/1ps
module stress;
    bit clk, rst_n, job_valid;
    logic [255:0] job_descriptor;
    wire job_ready, done_valid;
    wire [7:0] done_status;
    wire [3:0] mem_valid, mem_write;
    wire [39:0] mem_addr;
    wire [127:0] mem_wdata;
    wire [15:0] mem_wstrb;
    logic [3:0] mem_ready;
    logic [3:0] accepted[0:2];
    logic [127:0] reply[0:2];
    logic [31:0] ram[0:4095];
    wire [31:0] cycles_total, cycles_compute, cycles_wait;
    fp32_matmul_engine dut (.*, .done_ready(1'b1), .mem_rsp_valid(accepted[2]), .mem_rdata(reply[2]));
    integer count, denied, checked, cancels;
    bit [3:0] prefixes;

    task automatic tick;
        #1;
        mem_ready = 0;
        if (rst_n && ($urandom % 4 != 0))
            for (int b=0; b<4; ++b) if (mem_valid[b]) mem_ready = 4'b1 << b;
        if (rst_n && dut.prefix) mem_ready[3] = count[dut.sc_in_lane];
        #16;
        clk = 1;
        #1;
        // The rising edge sampled the previous response and current grant.
        // Capture request fields before that edge in the always block below.
        #22;
        clk = 0;
    endtask
    always @(posedge clk) begin
        if (!rst_n) begin
            for (int j=0; j<3; j++) accepted[j] <= 0;
        end else begin
            for (int j=2; j>0; j--) begin
                accepted[j] <= accepted[j-1];
                reply[j] <= reply[j-1];
            end
            accepted[0] <= mem_valid & mem_ready;
            if (dut.stream_read && dut.sc_in_lane==0) prefixes[dut.acc_rsp_idx[1:0]] <= 1;
            if (dut.spilling && dut.sc_out_valid && !mem_ready[3]) denied <= denied+1;
            if (dut.from_mem && dut.scale_reply && !dut.sc_in_ready) $fatal(1,"dropped prior");
            if (done_valid && (|(accepted[0] | accepted[1] | accepted[2] | mem_valid)))
                $fatal(1,"completion before drain");
            for (int b=0; b<4; b++) begin
                int addr;
                addr = b*1024 + int'(mem_addr[10*b+:10]);
                if (mem_ready[b] && mem_valid[b]) begin
                    reply[0][32*b+:32] <= mem_write[b] ? 0 : ram[addr];
                    if (mem_write[b])
                        for (int k=0; k<4; k++) if (mem_wstrb[4*b+k])
                            ram[addr][8*k+:8] <= mem_wdata[32*b+8*k+:8];
                end
            end
        end
    end

    task automatic reset;
        rst_n=0; job_valid=0;
        repeat(3) tick();
        rst_n=1; tick();
        if (!job_ready || done_valid) $fatal(1,"failed restart");
    endtask
    task automatic launch;
        job_valid=1; tick(); job_valid=0;
        if (job_ready) $fatal(1,"missed job");
    endtask

    initial begin
        integer fd, jobs, fault, timeout;
        logic [31:0] expected;
        logic [63:0] desc;
        fd=$fopen("vectors.txt","r");
        if (fd==0 || $fscanf(fd,"%d",jobs)!=1) $fatal(1,"no test vectors");
        reset();
        for (count=0; count<jobs; ++count) begin
            if ($fscanf(fd,"%h %d",desc,fault)!=2) $fatal(1,"bad descriptor");
            job_descriptor={192'd0,desc};
            for (int i=0;i<4096;i++) if ($fscanf(fd,"%h",ram[i])!=1) $fatal(1,"bad RAM");
            launch();
            timeout=0;
            while (!done_valid && timeout<100000) begin
                tick();
                timeout++;
            end
            if (!done_valid || done_status!=(fault!=0 ? 8'h84 : 8'h01))
                $fatal(1,"job %d timeout/status %h",count,done_status);
            if (fault==0)
                for (int i=0;i<4096;i++) begin
                    if ($fscanf(fd,"%h",expected)!=1) $fatal(1,"bad oracle");
                    if (ram[i]!==expected) $fatal(1,"job %0d addr %0d got %h expected %h",count,i,ram[i],expected);
                    checked++;
                end
            tick();
            if (fault!=0) reset();
        end
        if (dut.OVERLAP) begin
            if (prefixes!=4'b1111 || denied==0) $fatal(1,"insufficient stall coverage");
            // Exercise reset with reads outstanding, a write in flight and a live resumed row.
            job_descriptor={192'd0,32'h00401002,32'h00000204};
            for (int k=0;k<3;k++) begin
                launch();
                timeout=0;
                while (!((k==0 && |dut.read_pipe && !dut.scale_second) ||
                         (k==1 && dut.spilling && dut.sc_out_valid) ||
                         (k==2 && dut.scale_second && dut.from_mem && dut.scale_reply))) begin
                    tick();
                    timeout++; if (timeout>5000) $fatal(1,"missed abort point");
                end
                reset();
                cancels++;
            end
        end
        $display("PASS jobs=%0d checked_words=%0d prefix_mask=%b stalled_writes=%0d aborts=%0d",
                 jobs,checked,prefixes,denied,cancels);
        $finish;
    end
endmodule
