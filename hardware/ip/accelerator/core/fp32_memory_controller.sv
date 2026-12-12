// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Clean V3-only framed CRC-32C scratchpad & compute controller for Profile-2 Rev 2.
// Implements docs/spec/fp32-block-matmul.md:
//   - Single protocol version (3) with 6 opcodes:
//       INFO (0), READ (1), WRITE (2), RUN (3), STATS (4), WAIT (5)
//   - Full-bank 4 KiB burst transfers (MAX_TRANSFER_BYTES = 4096)
//   - Non-blocking RUN: validates descriptor synchronously, launches engine,
//     and immediately returns DONE (0x01) so host can overlap WRITE/READ on
//     the idle weight bank (!active_wbank) while compute executes
//   - Atomic 20-byte STATS telemetry snapshot readable at any time
//   - Clean WAIT barrier returning last_done_status (DONE or COMPUTE_FAULT)
module fp32_memory_controller #(
    parameter logic [31:0] CAPACITY_BYTES     = 32'd16384,
    parameter logic [31:0] MAX_TRANSFER_BYTES = 32'd4096
) (
    input  wire        clk,
    input  wire        rst_n,

    input  wire [31:0] h2c_data,
    input  wire        h2c_valid,
    output logic       h2c_ready,
    output logic [7:0] c2h_data,
    output logic       c2h_valid,
    input  wire        c2h_ready,
    output logic       irq,

    output logic       mem_valid,
    input  wire        mem_ready,
    output logic       mem_write,
    output logic [31:0] mem_addr,
    output logic [31:0] mem_wdata,
    input  wire        mem_rsp_valid,
    input  wire [31:0] mem_rdata,

    output wire        job_start_valid,
    input  wire        job_start_ready,
    output logic [255:0] job_descriptor,

    input  wire        compute_busy,
    input  wire        compute_faulted,
    input  wire        last_valid,
    input  wire        active_wbank,
    input  wire [7:0]  last_done_status,
    input  wire [31:0] cycles_total,
    input  wire [31:0] cycles_compute,
    input  wire [31:0] cycles_wait,
    input  wire [31:0] sram_ops
);
    logic h2c_ready_reg, c2h_valid_reg, irq_reg;
    logic [7:0] c2h_data_reg;
`ifdef SYNCHRONOUS_STATE_RESET
    assign h2c_ready = rst_n && h2c_ready_reg;
    assign c2h_valid = rst_n && c2h_valid_reg;
    assign c2h_data  = rst_n ? c2h_data_reg : 8'd0;
    assign irq       = rst_n && irq_reg;
`else
    assign h2c_ready = h2c_ready_reg;
    assign c2h_valid = c2h_valid_reg;
    assign c2h_data  = c2h_data_reg;
    assign irq       = irq_reg;
`endif

    localparam logic [7:0] INFO  = 8'h00,
                           READ  = 8'h01,
                           WRITE = 8'h02,
                           RUN   = 8'h03,
                           STATS = 8'h04,
                           WAIT  = 8'h05;

    localparam logic [7:0] ACCEPT        = 8'h00,
                           DONE          = 8'h01,
                           BAD_HEADER    = 8'h80,
                           BAD_ARGUMENT  = 8'h81,
                           OUT_OF_RANGE  = 8'h82,
                           BAD_CRC       = 8'h83,
                           COMPUTE_FAULT = 8'h84,
                           BUSY          = 8'h85;

    localparam logic [31:0] PROFILE2_CAPS = 32'h00000ff8;

    generate
        if (CAPACITY_BYTES != 32'd16384 ||
            MAX_TRANSFER_BYTES == 32'd0 || MAX_TRANSFER_BYTES[1:0] != 2'd0 ||
            MAX_TRANSFER_BYTES > 32'd4096) begin : invalid_parameters
            initial $fatal(1, "Profile-2 Rev 2 requires 16 KiB capacity and 4..4096 aligned max transfer");
        end
    endgenerate

    // Unfinalized CRC-32C (Castagnoli) byte & parallel 32-bit word step
    function automatic logic [31:0] crc_byte(
        input logic [31:0] previous, input logic [7:0] data
    );
        logic [31:0] value;
        value = previous ^ {24'd0, data};
        for (integer bit_index = 0; bit_index < 8; bit_index = bit_index + 1)
            value = (value >> 1) ^ (value[0] ? 32'h82f63b78 : 32'd0);
        crc_byte = value;
    endfunction

    function automatic logic [1023:0] crc_word_matrix();
        logic [31:0] basis;
        crc_word_matrix = '0;
        for (integer input_bit = 0; input_bit < 32; input_bit = input_bit + 1) begin
            basis = 32'd1 << input_bit;
            for (integer step = 0; step < 32; step = step + 1)
                basis = (basis >> 1) ^ (basis[0] ? 32'h82f63b78 : 32'd0);
            for (integer output_bit = 0; output_bit < 32; output_bit = output_bit + 1)
                crc_word_matrix[output_bit * 32 + input_bit] = basis[output_bit];
        end
    endfunction
    localparam logic [1023:0] CRC_WORD_MATRIX = crc_word_matrix();

    function automatic logic [31:0] crc_word(
        input logic [31:0] previous, input logic [31:0] data
    );
        for (integer bit_index = 0; bit_index < 32; bit_index = bit_index + 1)
            crc_word[bit_index] = ^((previous ^ data) &
                CRC_WORD_MATRIX[bit_index * 32 +: 32]);
    endfunction

    function automatic logic [7:0] info_byte(input logic [4:0] index);
        case (index)
            5'd0:  info_byte = CAPACITY_BYTES[7:0];
            5'd1:  info_byte = CAPACITY_BYTES[15:8];
            5'd2:  info_byte = CAPACITY_BYTES[23:16];
            5'd3:  info_byte = CAPACITY_BYTES[31:24];
            5'd4:  info_byte = MAX_TRANSFER_BYTES[7:0];
            5'd5:  info_byte = MAX_TRANSFER_BYTES[15:8];
            5'd6:  info_byte = MAX_TRANSFER_BYTES[23:16];
            5'd7:  info_byte = MAX_TRANSFER_BYTES[31:24];
            5'd8:  info_byte = PROFILE2_CAPS[7:0];
            5'd9:  info_byte = PROFILE2_CAPS[15:8];
            5'd10: info_byte = PROFILE2_CAPS[23:16];
            5'd11: info_byte = PROFILE2_CAPS[31:24];
            5'd12: info_byte = 8'd8;    // RUN descriptor words
            5'd16: info_byte = 8'd2;    // Profile-2 layout
            5'd20: info_byte = 8'd16;   // Max M
            5'd21: info_byte = 8'd64;   // Max N
            5'd22: info_byte = 8'd0;    // Max K[7:0]  (256 = 0x0100)
            5'd23: info_byte = 8'd1;    // Max K[15:8] (256 = 0x0100)
            5'd24: info_byte = 8'd16;   // Native lanes
            5'd28: info_byte = 8'd3;    // Profile-2 Rev 3
            default: info_byte = 8'd0;
        endcase
    endfunction

    typedef enum logic [4:0] {
        HEADER_START, HEADER_WORDS, HEADER_CHECK,
        STATUS_START, STATUS_BYTES,
        INFO_START, INFO_BYTES,
        STATS_START, STATS_BYTES,
        WAIT_COMPUTE,
        WRITE_DATA, WRITE_DRAIN, WRITE_CRC,
        READ_START, READ_DATA, BODY_CRC,
        RUN_DATA, RUN_CRC, RUN_CHECK, RUN_START,
        FAULT
    } state_t;

    state_t state, after_status;
    logic [1:0]  header_index, read_index;
    logic [4:0]  body_index;
    logic [2:0]  checksum_left;
    logic [2:0]  job_index;
    // Words 2..7 are reserved. CRC still sees every transmitted word.
    // Only a completely valid descriptor can reach the engine.
    logic reserved_nonzero;
    logic [31:0] command, address, remaining;
    logic [31:0] crc, checksum_shift;
    logic [23:0] read_tail;
    logic [7:0]  status_code;
    logic [159:0] stats_buf;

    wire [31:0] next_return_crc = crc_byte(crc, c2h_data_reg);
    assign job_start_valid = rst_n && (state == RUN_START);

    // Check if [address, address + remaining - 1] fits strictly inside idle weight bank !active_wbank
    wire idle_wbank = ~active_wbank;
    wire in_idle_wbank = (address[13:12] == {1'b0, idle_wbank}) &&
                         (({1'b0, address[11:0]} + remaining[12:0]) <= 13'd4096);

    // Synchronous descriptor validation for Profile-2 Rev 3 (Op = 4)
    wire [7:0]  d_op      = job_descriptor[7:0];
    wire [2:0]  d_wformat = job_descriptor[11:9];
    wire [1:0]  d_wscale  = job_descriptor[13:12];
    wire [1:0]  d_act     = job_descriptor[16:15];
    wire        d_requant = job_descriptor[17];
    wire [7:0]  d_m       = job_descriptor[39:32];
    wire [7:0]  d_n       = job_descriptor[47:40];
    wire [15:0] d_k       = job_descriptor[63:48];
    wire [7:0]  d_n_m1    = d_n - 8'd1;
    wire [2:0]  d_panels  = {1'b0, d_n_m1[5:4]} + 3'd1;
    wire [3:0]  d_blocks  = d_k[8:5];
    wire [5:0]  d_pb_units   = {3'd0, d_panels} * {2'd0, d_blocks};
    wire        d_wbank_over = ((d_wformat == 3'd3) && (d_pb_units > 6'd16)) ||
                               ((d_wformat == 3'd4) && (d_pb_units > 6'd8));
    wire [7:0]  d_mx_blocks  = {3'd0, d_m[4:0]} * {4'd0, d_blocks};
    wire        d_x_over     = (d_mx_blocks > 8'd64);
    wire [9:0]  d_sw_k32     = {6'd0, d_blocks} * {3'd0, d_n[6:0]};
    wire        d_sw_over    = (d_wscale == 2'd2) && (d_sw_k32 > 10'd256);
    wire        d_rq_bad     = d_requant && (|d_n[4:0]);
    wire desc_bad = (d_op != 8'd4) || (|job_descriptor[31:18]) || reserved_nonzero ||
                    (d_wformat > 3'd4) || (d_wscale == 2'd3) || (d_act == 2'd3) ||
                    (d_m == 8'd0) || (d_m > 8'd16) ||
                    (d_n == 8'd0) || (d_n > 8'd64) ||
                    (d_k < 16'd32) || (d_k > 16'd256) || (|d_k[4:0]) ||
                    d_wbank_over || d_x_over || d_sw_over || d_rq_bad;

    wire _unused_ctrl = &{1'b0, d_n_m1[7:6], d_n_m1[3:0]};

    // Write & Read 2-word staging FIFOs (full 1 word/clk throughput)
    logic [31:0] write_fifo [0:1];
    logic write_head, write_tail_index;
    logic [1:0] write_count;
    logic [2:0] pending;
    wire write_phase = (state == WRITE_DATA) || (state == WRITE_DRAIN);
    wire read_phase  = (state == READ_DATA);
    wire mem_fire    = mem_valid && mem_ready;
    wire write_push  = (state == WRITE_DATA) && h2c_valid && h2c_ready_reg;
    wire write_pop   = write_phase && mem_fire;
    wire [1:0] next_write_count = write_count + {1'b0, write_push} - {1'b0, write_pop};

    logic [31:0] read_fifo [0:1];
    logic read_head, read_tail_index;
    logic [1:0]  read_count, read_reserved;
    logic [29:0] read_words_left;
    wire read_pop  = read_phase && (read_count != 2'd0) &&
        (!c2h_valid_reg || (c2h_ready && (read_index == 2'd3) && (remaining != 32'd1)));
    wire read_push = read_phase && mem_rsp_valid;

    assign mem_valid = rst_n && ((write_phase && (write_count != 2'd0) &&
                                  ((pending < 3'd4) || mem_rsp_valid)) ||
                                 (read_phase && (read_words_left != 30'd0) && (read_reserved < 2'd2)));
    assign mem_write = write_phase;
    assign mem_addr  = address;
    assign mem_wdata = write_phase ? write_fifo[write_head] : 32'd0;

    // Reset-free payload FIFOs & atomic STATS snapshot buffer
    always_ff @(posedge clk) begin
        if (write_push) write_fifo[write_tail_index] <= h2c_data;
        if (read_push)  read_fifo[read_tail_index]   <= mem_rdata;
        if (state == STATS_START) begin
            stats_buf <= {
                sram_ops,
                cycles_wait,
                cycles_compute,
                cycles_total,
                21'd0, last_done_status, active_wbank, last_valid, compute_busy
            };
        end
    end

`ifdef SYNCHRONOUS_STATE_RESET
    always_ff @(posedge clk) begin
`else
    always_ff @(posedge clk or negedge rst_n) begin
`endif
        if (!rst_n) begin
            state <= HEADER_START;
            after_status <= HEADER_START;
            h2c_ready_reg <= 1'b0;
            c2h_data_reg <= 8'd0;
            c2h_valid_reg <= 1'b0;
            irq_reg <= 1'b0;
            header_index <= 2'd0;
            read_index <= 2'd0;
            body_index <= 5'd0;
            checksum_left <= 3'd0;
            command <= 32'd0;
            address <= 32'd0;
            remaining <= 32'd0;
            crc <= 32'hffffffff;
            checksum_shift <= 32'd0;
            read_tail <= 24'd0;
            status_code <= ACCEPT;
            write_head <= 1'b0;
            write_tail_index <= 1'b0;
            write_count <= 2'd0;
            pending <= 3'd0;
            read_head <= 1'b0;
            read_tail_index <= 1'b0;
            read_count <= 2'd0;
            read_reserved <= 2'd0;
            read_words_left <= 30'd0;
            job_index <= 3'd0;
            job_descriptor <= 256'd0;
            reserved_nonzero <= 1'b0;
        end else begin
            if (write_phase || read_phase) begin
                if (mem_fire) address <= address + 32'd4;
                case ({mem_fire, mem_rsp_valid})
                    2'b10: pending <= pending + 3'd1;
                    2'b01: pending <= pending - 3'd1;
                    default: begin end
                endcase
            end
            if (write_phase) begin
                write_count <= next_write_count;
                if (write_push) write_tail_index <= ~write_tail_index;
                if (write_pop)  write_head       <= ~write_head;
            end
            if (read_phase) begin
                if (mem_fire)  read_words_left <= read_words_left - 30'd1;
                if (read_push) read_tail_index <= ~read_tail_index;
                if (read_pop)  read_head       <= ~read_head;
                case ({read_push, read_pop})
                    2'b10: read_count <= read_count + 2'd1;
                    2'b01: read_count <= read_count - 2'd1;
                    default: begin end
                endcase
                case ({mem_fire, read_pop})
                    2'b10: read_reserved <= read_reserved + 2'd1;
                    2'b01: read_reserved <= read_reserved - 2'd1;
                    default: begin end
                endcase
            end

            case (state)
                HEADER_START: begin
                    header_index <= 2'd0;
                    crc <= 32'hffffffff;
                    h2c_ready_reg <= 1'b1;
                    write_head <= 1'b0;
                    write_tail_index <= 1'b0;
                    write_count <= 2'd0;
                    pending <= 3'd0;
                    read_head <= 1'b0;
                    read_tail_index <= 1'b0;
                    read_count <= 2'd0;
                    read_reserved <= 2'd0;
                    job_index <= 3'd0;
                    state <= HEADER_WORDS;
                end

                HEADER_WORDS: if (h2c_valid && h2c_ready_reg) begin
                    if (header_index == 2'd3) begin
                        h2c_ready_reg <= 1'b0;
                        if (h2c_data != ~crc) begin
                            status_code <= BAD_CRC;
                            after_status <= FAULT;
                            state <= STATUS_START;
                        end else state <= HEADER_CHECK;
                    end else begin
                        case (header_index)
                            2'd0: command   <= h2c_data;
                            2'd1: address   <= h2c_data;
                            2'd2: remaining <= h2c_data;
                            default: begin end
                        endcase
                        crc <= crc_word(crc, h2c_data);
                        header_index <= header_index + 2'd1;
                    end
                end

                HEADER_CHECK: begin
                    state <= STATUS_START;
                    after_status <= HEADER_START;
                    crc <= 32'hffffffff;
                    if (command[31:24] != 8'h4d || command[23:16] != 8'd3 ||
                        command[7:0] != 8'd0 || command[15:8] > WAIT) begin
                        status_code <= BAD_HEADER;
                    end else if (command[15:8] == INFO) begin
                        if (address != 32'd0 || remaining != 32'd0)
                            status_code <= BAD_ARGUMENT;
                        else begin
                            status_code <= ACCEPT;
                            after_status <= INFO_START;
                        end
                    end else if (command[15:8] == STATS) begin
                        if (address != 32'd0 || remaining != 32'd0)
                            status_code <= BAD_ARGUMENT;
                        else begin
                            status_code <= ACCEPT;
                            after_status <= STATS_START;
                        end
                    end else if (command[15:8] == WAIT) begin
                        if (address != 32'd0 || remaining != 32'd0)
                            status_code <= BAD_ARGUMENT;
                        else begin
                            status_code <= ACCEPT;
                            after_status <= WAIT_COMPUTE;
                        end
                    end else if (command[15:8] == RUN) begin
                        if (address != 32'd0 || remaining != 32'd32)
                            status_code <= BAD_ARGUMENT;
                        else if (compute_faulted) begin
                            status_code <= COMPUTE_FAULT;
                            after_status <= FAULT;
                        end else if (compute_busy)
                            status_code <= BUSY;
                        else begin
                            status_code <= ACCEPT;
                            after_status <= RUN_DATA;
                        end
                    end else if (address[1:0] != 2'd0 || remaining[1:0] != 2'd0 ||
                                 remaining == 32'd0 || remaining > MAX_TRANSFER_BYTES) begin
                        status_code <= BAD_ARGUMENT;
                    end else if (address >= CAPACITY_BYTES ||
                                 remaining > CAPACITY_BYTES - address) begin
                        status_code <= OUT_OF_RANGE;
                    end else if (compute_faulted) begin
                        status_code <= COMPUTE_FAULT;
                        after_status <= FAULT;
                    end else if (compute_busy && !in_idle_wbank) begin
                        status_code <= BUSY;
                    end else begin
                        status_code <= ACCEPT;
                        if (command[15:8] == WRITE) after_status <= WRITE_DATA;
                        else if (command[15:8] == READ) after_status <= READ_START;
                        else after_status <= HEADER_START;
                    end
                end

                STATUS_START: begin
                    c2h_data_reg <= status_code;
                    c2h_valid_reg <= 1'b1;
                    irq_reg <= 1'b1;
                    checksum_shift <= ~crc_byte(32'hffffffff, status_code);
                    checksum_left <= 3'd4;
                    state <= STATUS_BYTES;
                end

                STATUS_BYTES: if (c2h_valid_reg && c2h_ready) begin
                    if (checksum_left != 3'd0) begin
                        c2h_data_reg <= checksum_shift[7:0];
                        checksum_shift <= {8'd0, checksum_shift[31:8]};
                        checksum_left <= checksum_left - 3'd1;
                    end else begin
                        c2h_valid_reg <= 1'b0;
                        irq_reg <= (after_status == READ_START) ||
                                   (after_status == INFO_START) ||
                                   (after_status == STATS_START);
                        h2c_ready_reg <= (after_status == WRITE_DATA) ||
                                         (after_status == RUN_DATA);
                        state <= after_status;
                    end
                end

                INFO_START: begin
                    body_index <= 5'd0;
                    c2h_data_reg <= info_byte(5'd0);
                    c2h_valid_reg <= 1'b1;
                    state <= INFO_BYTES;
                end

                INFO_BYTES: if (c2h_valid_reg && c2h_ready) begin
                    crc <= next_return_crc;
                    if (body_index == 5'd31) begin
                        c2h_data_reg <= ~next_return_crc[7:0];
                        checksum_shift <= {8'd0, ~next_return_crc[31:8]};
                        checksum_left <= 3'd3;
                        state <= BODY_CRC;
                    end else begin
                        body_index <= body_index + 5'd1;
                        c2h_data_reg <= info_byte(body_index + 5'd1);
                    end
                end

                STATS_START: begin
                    body_index <= 5'd0;
                    c2h_data_reg <= {last_done_status[4:0], active_wbank, last_valid, compute_busy};
                    c2h_valid_reg <= 1'b1;
                    state <= STATS_BYTES;
                end

                STATS_BYTES: if (c2h_valid_reg && c2h_ready) begin
                    crc <= next_return_crc;
                    if (body_index == 5'd19) begin
                        c2h_data_reg <= ~next_return_crc[7:0];
                        checksum_shift <= {8'd0, ~next_return_crc[31:8]};
                        checksum_left <= 3'd3;
                        state <= BODY_CRC;
                    end else begin
                        body_index <= body_index + 5'd1;
                        c2h_data_reg <= stats_buf[8 * (body_index + 5'd1) +: 8];
                    end
                end

                WAIT_COMPUTE: begin
                    if (!compute_busy) begin
                        status_code <= last_done_status;
                        if (last_done_status == COMPUTE_FAULT) after_status <= FAULT;
                        else after_status <= HEADER_START;
                        state <= STATUS_START;
                    end
                end

                WRITE_DATA: begin
                    h2c_ready_reg <= next_write_count < 2'd2;
                    if (write_push) begin
                        crc <= crc_word(crc, h2c_data);
                        remaining <= remaining - 32'd4;
                        if (remaining == 32'd4) begin
                            h2c_ready_reg <= 1'b0;
                            state <= WRITE_DRAIN;
                        end
                    end
                end

                WRITE_DRAIN: if (write_count == 2'd0 && pending == 3'd0) begin
                    h2c_ready_reg <= 1'b1;
                    state <= WRITE_CRC;
                end

                WRITE_CRC: if (h2c_valid && h2c_ready_reg) begin
                    h2c_ready_reg <= 1'b0;
                    if (h2c_data == ~crc) begin
                        status_code <= DONE;
                        after_status <= HEADER_START;
                    end else begin
                        status_code <= BAD_CRC;
                        after_status <= FAULT;
                    end
                    state <= STATUS_START;
                end

                READ_START: begin
                    read_words_left <= remaining[31:2];
                    state <= READ_DATA;
                end

                READ_DATA: begin
                    if (read_pop) begin
                        c2h_data_reg <= read_fifo[read_head][7:0];
                        read_tail <= read_fifo[read_head][31:8];
                        read_index <= 2'd0;
                        c2h_valid_reg <= 1'b1;
                    end
                    if (c2h_valid_reg && c2h_ready) begin
                        crc <= next_return_crc;
                        remaining <= remaining - 32'd1;
                        if (remaining == 32'd1) begin
                            c2h_data_reg <= ~next_return_crc[7:0];
                            checksum_shift <= {8'd0, ~next_return_crc[31:8]};
                            checksum_left <= 3'd3;
                            state <= BODY_CRC;
                        end else if (read_index != 2'd3) begin
                            c2h_data_reg <= read_tail[7:0];
                            read_tail <= {8'd0, read_tail[23:8]};
                            read_index <= read_index + 2'd1;
                        end else if (!read_pop) begin
                            c2h_valid_reg <= 1'b0;
                        end
                    end
                end

                BODY_CRC: if (c2h_valid_reg && c2h_ready) begin
                    if (checksum_left != 3'd0) begin
                        c2h_data_reg <= checksum_shift[7:0];
                        checksum_shift <= {8'd0, checksum_shift[31:8]};
                        checksum_left <= checksum_left - 3'd1;
                    end else begin
                        c2h_valid_reg <= 1'b0;
                        irq_reg <= 1'b0;
                        state <= HEADER_START;
                    end
                end

                RUN_DATA: if (h2c_valid && h2c_ready_reg) begin
                    case (job_index)
                        3'd0: begin
                            job_descriptor[31:0] <= h2c_data;
                            reserved_nonzero <= 1'b0;
                        end
                        3'd1: job_descriptor[63:32] <= h2c_data;
                        default: reserved_nonzero <= reserved_nonzero || (|h2c_data);
                    endcase
                    crc <= crc_word(crc, h2c_data);
                    if (job_index == 3'd7) state <= RUN_CRC;
                    else job_index <= job_index + 3'd1;
                end

                RUN_CRC: if (h2c_valid && h2c_ready_reg) begin
                    h2c_ready_reg <= 1'b0;
                    if (h2c_data != ~crc) begin
                        status_code <= BAD_CRC;
                        after_status <= FAULT;
                        state <= STATUS_START;
                    end else state <= RUN_CHECK;
                end

                RUN_CHECK: begin
                    if (desc_bad) begin
                        status_code <= BAD_ARGUMENT;
                        after_status <= HEADER_START;
                        state <= STATUS_START;
                    end else begin
                        state <= RUN_START;
                    end
                end

                RUN_START: if (job_start_valid && job_start_ready) begin
                    // Non-blocking launch: immediately return DONE so host can overlap
                    // WRITE/READ on !active_wbank or query STATS while compute executes.
                    status_code <= DONE;
                    after_status <= HEADER_START;
                    state <= STATUS_START;
                end

                FAULT: begin
                    // Locked until reset.
                end

                default: begin
                    h2c_ready_reg <= 1'b0;
                    c2h_valid_reg <= 1'b0;
                    irq_reg <= 1'b0;
                    state <= FAULT;
                end
            endcase
        end
    end
endmodule

`default_nettype wire
