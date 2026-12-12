// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Prototype-only CRC memory exerciser. Connect to stream_link_host's LOCAL
// interface. Start only after link_active; errors require coordinated reset.
// Each iteration writes and verifies 256 bytes. Optional V2 COPY uses a second
// non-overlapping block. INFO is checked first; settings latch only at start.
module link_test_engine #(
    parameter integer TIMEOUT_CYCLES = 10000000
) (
    input wire clk, rst_n, link_active,
    input wire start, stop, stall_enable, compute_enable,
    input wire [31:0] repetitions, // Zero means continuous until stop.
    output logic [31:0] tx_data,
    output wire tx_valid,
    input wire tx_ready,
    input wire [7:0] rx_data,
    input wire rx_valid,
    output wire rx_ready,
    output wire busy, done, failed,
    output logic [31:0] completed_pairs,
    output logic [63:0] verified_bytes,
    output logic [7:0] error_code,
    output logic [31:0] first_error_index,
    output logic [7:0] expected_byte, actual_byte,
    output wire [3:0] state_debug
);
    // Error codes: 1 status CRC, 2 status value, 3 INFO CRC, 4 capability,
    // 5 readback mismatch, 6 data CRC, 7 no-progress timeout, 8 unexpected
    // response, 9 link_active lost. No retries or error masking.
    typedef enum logic [3:0] {
        IDLE, HEADER, STATUS, INFO_DATA, READ_DATA, RETURN_CRC,
        WRITE_DATA, WRITE_CRC, FINISHED, FAILED, JOB_DATA, JOB_CRC
    } state_t;
    state_t state;
    localparam logic [1:0] INFO = 0, READ = 1, WRITE = 2, RUN = 3;
    logic [1:0] command, header_index;
    logic [8:0] receive_index;
    logic [5:0] word_index;
    logic [31:0] crc, address, capacity, info_capacity, info_maximum;
    logic [31:0] info_job_words;
    logic [7:0] info_capabilities;
    logic [31:0] requested_pairs, lfsr, watchdog;
    logic [7:0] status_code;
    logic expect_done, previous_start, stop_requested, use_stalls, use_compute;
    logic [5:0] stall_counter;
    logic [3:0] transmit_pause;
    logic mismatch;
    logic [31:0] mismatch_index;
    logic [7:0] mismatch_expected, mismatch_actual;

    function automatic logic [31:0] crc_byte(input logic [31:0] previous,
                                             input logic [7:0] data);
        logic [31:0] value;
        value = previous ^ {24'd0, data};
        for (integer i = 0; i < 8; i = i + 1)
            value = (value >> 1) ^ (value[0] ? 32'h82f63b78 : 32'd0);
        crc_byte = value;
    endfunction
    // Same balanced CRC-32C transform as the production memory controller.
    function automatic logic [1023:0] crc_word_matrix();
        logic [31:0] basis;
        crc_word_matrix = '0;
        for (integer i = 0; i < 32; i = i + 1) begin
            basis = 32'd1 << i;
            for (integer j = 0; j < 32; j = j + 1)
                basis = (basis >> 1) ^ (basis[0] ? 32'h82f63b78 : 32'd0);
            for (integer j = 0; j < 32; j = j + 1)
                crc_word_matrix[j*32+i] = basis[j];
        end
    endfunction
    localparam logic [1023:0] CRC_MATRIX = crc_word_matrix();
    function automatic logic [31:0] crc_word(input logic [31:0] previous,
                                             input logic [31:0] data);
        for (integer i = 0; i < 32; i = i + 1)
            crc_word[i] = ^((previous ^ data) & CRC_MATRIX[i*32+:32]);
    endfunction
    function automatic logic [31:0] prng_next(input logic [31:0] previous);
        logic [31:0] value;
        value = previous ^ (previous << 13);
        value = value ^ (value >> 17);
        prng_next = value ^ (value << 5);
    endfunction
    wire [31:0] pattern_seed = (32'h6d2b79f5 ^ completed_pairs) | 32'd1;
    logic [31:0] pattern_word;
    always_comb begin
        case (completed_pairs[1:0])
            2'd0: pattern_word = word_index[0] ? 32'h55555555 : 32'haaaaaaaa;
            2'd1: pattern_word = 32'd1 << word_index[4:0];
            2'd2: pattern_word = ~(32'd1 << word_index[4:0]);
            default: pattern_word = lfsr;
        endcase
    end
    wire [7:0] expected_data = pattern_word[8*receive_index[1:0]+:8];
    wire [31:0] checksum = ~crc;
    // Visit every whole block. The next block is also this iteration's COPY
    // destination; wrapping is safe once INFO confirms at least two blocks.
    wire [31:0] next_address = address >= capacity - 32'd256 ||
        capacity - address < 32'd512 ? 32'd0 : address + 32'd256;
    wire [31:0] read_address = use_compute ? next_address : address;
    wire receiving = state == STATUS || state == INFO_DATA ||
                     state == READ_DATA || state == RETURN_CRC;
    assign tx_valid = rst_n && (state == HEADER || state == WRITE_DATA ||
                               state == WRITE_CRC || state == JOB_DATA ||
                               state == JOB_CRC) && transmit_pause == 0;
    // Pauses are introduced only after an accepted TX beat, so an offered
    // valid/data pair never withdraws while backpressured.
    assign rx_ready = rst_n && receiving && (!use_stalls || stall_counter >= 16);
    assign busy = state != IDLE && state != FINISHED && state != FAILED;
    assign done = state == FINISHED;
    assign failed = state == FAILED;
    assign state_debug = state;
    wire tx_fire = tx_valid && tx_ready;
    wire rx_fire = rx_valid && rx_ready;
    always_comb begin
        tx_data = 0;
        if (state == HEADER) begin
            case (header_index)
                0: tx_data = (use_compute ? 32'h4d020000 : 32'h4d010000) |
                             {22'd0, command, 8'd0};
                1: tx_data = command == INFO || command == RUN ? 32'd0 :
                             command == READ ? read_address : address;
                2: tx_data = command == INFO ? 32'd0 : command == RUN ? 32'd16 : 32'd256;
                default: tx_data = checksum;
            endcase
        end else if (state == WRITE_DATA) tx_data = pattern_word;
        else if (state == JOB_DATA) begin
            case (word_index)
                0: tx_data = 32'd1; // COPY operation.
                1: tx_data = address;
                2: tx_data = next_address;
                default: tx_data = 32'd64;
            endcase
        end else if (state == WRITE_CRC || state == JOB_CRC) tx_data = checksum;
    end

    task automatic fail(input logic [7:0] code, input logic [31:0] index,
                        input logic [7:0] expected, input logic [7:0] actual);
        state <= FAILED;
        error_code <= code;
        first_error_index <= index;
        expected_byte <= expected;
        actual_byte <= actual;
    endtask

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE;
            command <= INFO;
            header_index <= 0;
            receive_index <= 0;
            word_index <= 0;
            crc <= 32'hffffffff;
            address <= 0;
            capacity <= 0;
            info_capacity <= 0;
            info_maximum <= 0;
            info_capabilities <= 0;
            info_job_words <= 0;
            requested_pairs <= 0;
            lfsr <= 0;
            watchdog <= 0;
            status_code <= 0;
            expect_done <= 0;
            previous_start <= 0;
            stop_requested <= 0;
            use_stalls <= 0;
            use_compute <= 0;
            stall_counter <= 0;
            transmit_pause <= 0;
            mismatch <= 0;
            mismatch_index <= 0;
            mismatch_expected <= 0;
            mismatch_actual <= 0;
            completed_pairs <= 0;
            verified_bytes <= 0;
            error_code <= 0;
            first_error_index <= 0;
            expected_byte <= 0;
            actual_byte <= 0;
        end else begin
            previous_start <= start;
            stall_counter <= stall_counter + 1'b1;
            if (busy && stop) stop_requested <= 1;
            if (transmit_pause != 0) transmit_pause <= transmit_pause - 1'b1;
            else if (tx_fire && use_stalls) transmit_pause <= 4'd9;
            if (!busy || tx_fire || rx_fire) watchdog <= 0;
            else watchdog <= watchdog + 1'b1;

            // Detect an extra response even after a nominally completed run.
            if ((busy || done) && rx_valid && !receiving)
                fail(8, {23'd0, receive_index}, 0, rx_data);
            else if (busy && !link_active)
                fail(9, 0, 1, 0);
            else if (busy && !tx_fire && !rx_fire && watchdog == 32'(TIMEOUT_CYCLES-1))
                fail(7, {28'd0, state}, 0, 0);
            else case (state)
                IDLE: if (start && !previous_start && link_active) begin
                    state <= HEADER;
                    requested_pairs <= repetitions;
                    use_stalls <= stall_enable;
                    use_compute <= compute_enable;
                end
                HEADER: if (tx_fire) begin
                    if (header_index == 3) begin
                        state <= STATUS;
                        receive_index <= 0;
                        crc <= 32'hffffffff;
                    end else begin
                        crc <= crc_word(crc, tx_data);
                        header_index <= header_index + 1'b1;
                    end
                end
                STATUS: if (rx_fire) begin
                    receive_index <= receive_index + 1'b1;
                    if (receive_index == 0) begin
                        status_code <= rx_data;
                        crc <= crc_byte(32'hffffffff, rx_data);
                    end else if (rx_data != checksum[8*(receive_index-1)+:8])
                        fail(1, {23'd0, receive_index}, checksum[8*(receive_index-1)+:8], rx_data);
                    else if (receive_index == 4) begin
                        if (status_code != (expect_done ? 8'd1 : 8'd0))
                            fail(2, 0, expect_done ? 8'd1 : 8'd0, status_code);
                        else begin
                            receive_index <= 0;
                            crc <= 32'hffffffff;
                            word_index <= 0;
                            lfsr <= pattern_seed;
                            if (expect_done) begin
                                command <= use_compute && command == WRITE ? RUN : READ;
                                header_index <= 0;
                                expect_done <= 0;
                                state <= HEADER;
                            end else if (command == INFO) state <= INFO_DATA;
                            else if (command == WRITE) state <= WRITE_DATA;
                            else if (command == RUN) state <= JOB_DATA;
                            else begin
                                mismatch <= 0;
                                state <= READ_DATA;
                            end
                        end
                    end
                end
                INFO_DATA: if (rx_fire) begin
                    crc <= crc_byte(crc, rx_data);
                    case (receive_index[3:2])
                        0: info_capacity[8*receive_index[1:0]+:8] <= rx_data;
                        1: info_maximum[8*receive_index[1:0]+:8] <= rx_data;
                        // Only COPY is required. Future capability bits are
                        // ignored, but all four bytes remain CRC protected.
                        2: if (receive_index[1:0] == 0) info_capabilities <= rx_data;
                        3: info_job_words[8*receive_index[1:0]+:8] <= rx_data;
                    endcase
                    if (receive_index == (use_compute ? 9'd15 : 9'd7)) begin
                        receive_index <= 0;
                        state <= RETURN_CRC;
                    end else receive_index <= receive_index + 1'b1;
                end
                WRITE_DATA: if (tx_fire) begin
                    crc <= crc_word(crc, tx_data);
                    lfsr <= prng_next(lfsr);
                    if (word_index == 63) state <= WRITE_CRC;
                    else word_index <= word_index + 1'b1;
                end
                JOB_DATA: if (tx_fire) begin
                    crc <= crc_word(crc, tx_data);
                    if (word_index == 3) state <= JOB_CRC;
                    else word_index <= word_index + 1'b1;
                end
                WRITE_CRC, JOB_CRC: if (tx_fire) begin
                    state <= STATUS;
                    receive_index <= 0;
                    crc <= 32'hffffffff;
                    expect_done <= 1;
                end
                READ_DATA: if (rx_fire) begin
                    crc <= crc_byte(crc, rx_data);
                    // Payload is provisional until its CRC passes.
                    if (rx_data != expected_data && !mismatch) begin
                        mismatch <= 1;
                        mismatch_index <= read_address + {23'd0, receive_index};
                        mismatch_expected <= expected_data;
                        mismatch_actual <= rx_data;
                    end
                    if (receive_index[1:0] == 3) begin
                        word_index <= word_index + 1'b1;
                        lfsr <= prng_next(lfsr);
                    end
                    if (receive_index == 255) begin
                        receive_index <= 0;
                        state <= RETURN_CRC;
                    end else receive_index <= receive_index + 1'b1;
                end
                RETURN_CRC: if (rx_fire) begin
                    if (rx_data != checksum[8*receive_index[1:0]+:8])
                        fail(command == INFO ? 8'd3 : 8'd6, {23'd0, receive_index},
                             checksum[8*receive_index[1:0]+:8], rx_data);
                    else if (receive_index != 3) receive_index <= receive_index + 1'b1;
                    else if (command == INFO) begin
                        if (info_capacity < (use_compute ? 32'd512 : 32'd256) || info_maximum < 256 ||
                            info_capacity[1:0] != 0 || info_maximum[1:0] != 0 ||
                            info_maximum > info_capacity)
                            fail(4, 0, 0, 0);
                        else if (use_compute && !info_capabilities[0])
                            fail(4, 8, 1, info_capabilities[7:0]);
                        else if (use_compute && info_job_words != 4)
                            fail(4, 12, 4, info_job_words[7:0]);
                        else begin
                            capacity <= info_capacity;
                            command <= WRITE;
                            header_index <= 0;
                            crc <= 32'hffffffff;
                            state <= HEADER;
                        end
                    end else if (mismatch)
                        fail(5, mismatch_index, mismatch_expected, mismatch_actual);
                    else begin
                        completed_pairs <= completed_pairs + 1'b1;
                        verified_bytes <= verified_bytes + 64'd256;
                        if (stop_requested || stop || (requested_pairs != 0 &&
                            completed_pairs + 32'd1 >= requested_pairs)) state <= FINISHED;
                        else begin
                            address <= next_address;
                            command <= WRITE;
                            header_index <= 0;
                            crc <= 32'hffffffff;
                            state <= HEADER;
                        end
                    end
                end
                default: begin end // FINISHED/FAILED require coordinated reset.
            endcase
        end
    end
endmodule

`default_nettype wire
