// SPDX-License-Identifier: Apache-2.0
`default_nettype none
// One command from reset. Observe only the controller's ports. The host sends
// consecutive words and waits for all five ACCEPT bytes before sending a body.
module transactions #(parameter KIND=0) (
    input wire clk, can_receive, issue_ready, response_ready, launch_ready
);
    localparam HEADER = KIND==0, RUN = KIND==1, WRITE = KIND==2, RESET = KIND==3;
    (* anyseq *) reg reset_n, request;
    (* anyconst *) reg [255:0] words;
    (* anyconst *) reg [31:0] address, length;
    (* anyconst *) reg busy, fault, bank, read_op;
    wire [31:0] cmd = RUN ? 32'h4d030300 : HEADER && read_op ? 32'h4d030100 : 32'h4d030200;
    wire [31:0] addr = RUN ? 0 : WRITE ? 32'h1ff8 : address;
    wire [31:0] len = RUN ? 32 : WRITE ? 8 : length;
    wire [7:0] expected;
    wire bad;
    access_policy a(addr, len, busy, fault, bank, expected);
    run_policy r(words, bad);

    function automatic [31:0] crc(input [31:0] seed, data, input integer bits);
        integer i;
        begin
            crc = seed ^ data;
            for (i=0; i<bits; i=i+1)
                crc = (crc >> 1) ^ (crc[0] ? 32'h82f63b78 : 0);
        end
    endfunction

    // Same CRC update in a parallel form so ABC can share the XOR network.
    function automatic [1023:0] taps();
        integer i, j;
        reg [31:0] basis;
        begin
            for (i=0; i<32; i=i+1) begin
                basis = crc(0, 32'd1 << i, 32);
                for (j=0; j<32; j=j+1) taps[32*j+i] = basis[j];
            end
        end
    endfunction
    localparam [1023:0] MASK = taps();

    // Host sequence. Header words 2..5, status 8..12, payload from 13.
    // WRITE holds its CRC during drain (15). RUN waits at 23 for launch.
    // The first status in a body test is consumed immediately.
    // Final status 25..29. Response, launch and memory delays are symbolic.
    reg [5:0] step = 0;
    reg [31:0] checksum;
    reg [1:0] issued=0, retired=0;
    wire rst_n = RESET ? reset_n : step != 0;
    (* anyconst *) reg corrupt;
    wire header = step >= 2 && step <= 5;
    wire body = !HEADER && step >= 13 && step <= (RUN ? 20 : 14);
    wire payload_crc = RUN ? step == 21 : WRITE && (step == 15 || step == 16);
    wire tx = header || body || payload_crc;
    wire [31:0] data = step == 2 ? cmd : step == 3 ? addr : step == 4 ? len :
                        body ? words[32*(step-13) +: 32] : (~checksum ^ (corrupt && payload_crc));
    wire first = step >= 8 && step <= 12;
    wire last = step >= 25 && step <= 29;
    wire ready = HEADER || last ? can_receive : 1'b1;
    wire [7:0] code = first ? (HEADER ? expected : 0) : corrupt ? 8'h83 : RUN && bad ? 8'h81 : 1;
    wire [39:0] frame = {~crc('1, {24'd0, code}, 8), code};
    wire input_ready, valid, launch, mem_valid, mem_write, irq;
    wire [7:0] result;
    wire [255:0] descriptor;
    wire [31:0] mem_addr, mem_wdata;
    wire response = response_ready && retired < issued;

    fp32_memory_controller dut (
        .clk(clk), .rst_n(rst_n), .irq(irq), .h2c_ready(input_ready),
        .h2c_data(RESET ? address : data), .h2c_valid(RESET ? request : tx),
        .c2h_data(result), .c2h_valid(valid), .c2h_ready(ready),
        .compute_busy(HEADER ? busy : WRITE), .compute_faulted(HEADER && fault),
        .active_wbank(HEADER && bank),
        .job_start_valid(launch), .job_start_ready(launch_ready), .job_descriptor(descriptor),
        .mem_valid(mem_valid), .mem_ready(issue_ready), .mem_addr(mem_addr),
        .mem_write(mem_write), .mem_wdata(mem_wdata), .mem_rsp_valid(response),
        .last_valid(1'b0), .last_done_status(8'd0), .cycles_total(32'd0),
        .cycles_compute(32'd0), .cycles_wait(32'd0), .sram_ops(32'd0), .mem_rdata(32'd0)
    );

    // Start with arbitrary controller state. A reset discards the old frame.
    reg reset_seen=0, released=0;
    always @(posedge clk) if (RESET) begin
        reset_seen <= !rst_n;
        released <= rst_n && reset_seen;
        if (!rst_n || reset_seen || released) begin
            reset_quiet: assert (!mem_valid && !launch && !valid && !irq && result==0);
            reset_ready: assert (input_ready == (rst_n && released));
        end
    end else begin
        if (step==1 || first) checksum <= '1;
        else if (tx && input_ready)
            for (integer i=0; i<32; i=i+1)
                checksum[i] <= ^((checksum ^ data) & MASK[i*32 +: 32]);

        if (first || last) begin
            if (ready) step <= HEADER && step==12 ? 30 : step+1;
        end else if (RUN && step==21 && corrupt) step <= 24;
        else if (RUN && step==22 && bad) step <= 24;
        else if (RUN && step==23) begin
            if (launch_ready) step <= 24;
        end else if (WRITE && step==15) begin
            if (retired==2) step <= 16;
        end else if (WRITE && step==16) step <= 24;
        else if (step < 30) step <= step+1;

        if (step < 30 || !HEADER) begin
            handshake: assert (input_ready == ((tx && !(WRITE && step==15)) ||
                              (step==30 && $past(step)==30 && !corrupt)));
            status_valid: assert (valid == (first || last));
            if (first || last) begin
                status_bytes: assert (result == frame[8*(step - (first ? 8 : 25)) +: 8]);
            end
            launch_once: assert (launch == (RUN && step==23));
            if (launch) launch_data: assert (descriptor == words);
            if (!WRITE) no_access: assert (!mem_valid);
        end

        if (WRITE) begin
            if (mem_valid && issue_ready) issued <= issued+1;
            if (response) retired <= retired+1;
            issue: assert (mem_valid == (issued < (step <= 13 ? 0 : step==14 ? 1 : 2)));
            if (mem_valid) begin
                write_address: assert (mem_write && mem_addr == addr + 4*issued);
                write_payload: assert (mem_wdata == (issued==0 ? words[31:0] : words[63:32]));
            end
        end

        if (HEADER) if (step==12 && ready && busy && !fault && !bank && addr==32'h1ffc) begin
            cover (!read_op && len==4 && expected==0);
            cover (!read_op && len==8 && expected==8'h85);
            cover (read_op && len==4 && expected==0);
            cover (read_op && len==8 && expected==8'h85);
        end
        if (RUN) begin
            cover (step==30 && !corrupt && !bad);
            cover (step==30 && corrupt && !bad);
            cover (step==30 && !corrupt && bad && words[95:64]!=0 && words[127:96]!=0);
        end
        if (WRITE) cover (step==30 && !corrupt && retired==2 && words[31:0]!=words[63:32]);
    end
endmodule
