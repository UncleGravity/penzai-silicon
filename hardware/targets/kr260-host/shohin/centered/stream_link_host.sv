// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Portable host bridge. All local logic uses clk; link_clk is a registered
// output, never an internal clock. The optional delayed-clock candidate uses
// a related launch clock only for its physical output. Target STA is required.
module stream_link_host #(
    parameter integer QUARTER_CYCLES = 25,
    parameter bit BYTE_LAUNCH = 0
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        pin_enable,
`ifdef HOST_DELAYED_CLOCK
    // Related 100 MHz rising edge at base +1 ns, independent of sample phase.
    input  wire        launch_clk,
`ifdef HOST_DUTY_CLOCK
    input  wire        late_launch_clk,
    input  wire        phase2_clk,
    input  wire        phase3_clk,
`endif
`endif
`ifdef HOST_PHASE_SWEEP
    // Bench only: related 100 MHz clock, bounded to +/-2 ns about clk.
    input  wire        sample_clk,
`endif
    input  wire [31:0] tx_data,
    input  wire        tx_valid,
    output wire        tx_ready,
    output logic [7:0] rx_data,
    output logic       rx_valid,
    input  wire        rx_ready,
    output logic       active,
    output wire        stop_ready,

    output logic       link_clk,
    output logic       link_rst_n,
    output wire [31:0] h2c_data,
    output logic       h2c_valid,
    input  wire        h2c_ready,
    input  wire [7:0]  c2h_data,
    input  wire        c2h_valid,
    output logic       c2h_ready
);
`ifdef HOST_DUTY_CLOCK
`ifndef HOST_DELAYED_CLOCK
    initial $fatal(1, "HOST_DUTY_CLOCK requires HOST_DELAYED_CLOCK");
`endif
`endif
    localparam integer COUNT_W = (QUARTER_CYCLES > 1) ? $clog2(QUARTER_CYCLES) : 1;
    generate
        if (QUARTER_CYCLES < 1) begin : invalid_divider
            initial $fatal(1, "QUARTER_CYCLES must be positive");
        end
    endgenerate

    (* async_reg = "true" *) logic [1:0] reset_sync;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) reset_sync <= 2'b00;
        else reset_sync <= {reset_sync[0], 1'b1};
    end
    wire local_rst_n = reset_sync[1];
    logic [COUNT_W-1:0] count;
    logic [1:0] phase;
    logic [3:0] startup;
    // At Q=1, phase 3 is base +30 ns. The physical fall is base +24.5 ns.
    assign stop_ready = phase == 2'd3;
    logic [31:0] tx_buffer;
    logic tx_full;

`ifdef HOST_DELAYED_CLOCK
`ifndef HOST_PHASE_SWEEP
    initial $fatal(1, "HOST_DELAYED_CLOCK requires HOST_PHASE_SWEEP");
`endif
    logic predicted_link_clk, launch_reset_n;
    // Prepare the NEXT base-edge divider decision on the preceding falling
    // edge. TX data is not sampled early. The related +1 ns output edge has
    // 6 ns for this data and reset-release path at a 100 MHz base clock.
    always_ff @(negedge clk or negedge local_rst_n) begin
        if (!local_rst_n) begin
            predicted_link_clk <= 1'b0;
            launch_reset_n <= 1'b0;
        end else begin
            launch_reset_n <= 1'b1;
            if (count == COUNT_W'(QUARTER_CYCLES - 1)) begin
                case (phase)
                    2'd0: begin
                        predicted_link_clk <= 1'b1;
                    end
                    2'd2: predicted_link_clk <= 1'b0;
                    default: begin end
                endcase
            end
        end
    end
    // Asynchronous assertion remains immediate; release is prepared with the
    // predictor rather than crossing from a base rising edge in only 1 ns.
`ifdef HOST_DUTY_CLOCK
    // Two related launch registers carry the same divider state. Their
    // 20*Q ns high windows overlap by 20*Q-3 ns, so OR extends only the
    // falling edge: base+1 ns rise, base+24.5 ns fall at Q=1. Ordinary FFs
    // avoid the HDIO DDR primitive's 4 ns minimum pulse requirement.
    logic link_clock_early, link_clock_late;
    always_ff @(posedge launch_clk or negedge launch_reset_n) begin
        if (!launch_reset_n) link_clock_early <= 1'b0;
        else link_clock_early <= predicted_link_clk;
    end
    always_ff @(posedge late_launch_clk or negedge launch_reset_n) begin
        if (!launch_reset_n) link_clock_late <= 1'b0;
        else link_clock_late <= predicted_link_clk;
    end
    assign link_clk = link_clock_early | link_clock_late;
`else
    always_ff @(posedge launch_clk or negedge launch_reset_n) begin
        if (!launch_reset_n) link_clk <= 1'b0;
        else link_clk <= predicted_link_clk;
    end
`endif
`endif

    logic [31:0] single_data;
    logic launch_valid, launch_load;
    generate
        if (!BYTE_LAUNCH) begin : single_launch
            assign h2c_data = single_data;
        end else begin : byte_launch
`ifdef HOST_DUTY_CLOCK
            if (QUARTER_CYCLES != 1) initial $fatal(1, "Byte launches require 25 MHz");
            // Physical bytes 3..0 use logical bytes 0,2,1,3. Commit a single
            // word at +10 ns. Copy the last two bytes at +15 ns so refilling
            // tx_buffer at +20 ns cannot tear the word or race their enables.
            logic late_load;
            logic [15:0] late_word;
            logic [7:0] byte0, byte1, byte2, byte3;
            assign h2c_data = {byte3, byte1, byte2, byte0};
            always_ff @(negedge clk or negedge local_rst_n) begin
                if (!local_rst_n) begin
                    late_load <= 1'b0;
                    late_word <= '0;
                end else begin
                    late_load <= launch_load;
                    late_word <= {tx_buffer[15:8], tx_buffer[31:24]};
                end
            end
            // All clocks derive from one MMCM. Times are relative to the
            // 100 MHz phase-0 edge. The forwarded rise is at +1 ns.
            always_ff @(negedge phase2_clk or negedge local_rst_n)
                if (!local_rst_n) byte0 <= '0;
                else if (launch_load) byte0 <= tx_buffer[7:0]; // +17 ns
            always_ff @(negedge late_launch_clk or negedge local_rst_n)
                if (!local_rst_n) byte1 <= '0;
                else if (launch_load) byte1 <= tx_buffer[23:16];  // +19.5 ns
            always_ff @(posedge launch_clk or negedge launch_reset_n)
                if (!launch_reset_n) byte2 <= '0;
                else if (late_load) byte2 <= late_word[15:8];    // +21 ns
            always_ff @(posedge phase3_clk or negedge launch_reset_n)
                if (!launch_reset_n) byte3 <= '0;
                else if (late_load) byte3 <= late_word[7:0];     // +23 ns
`else
            initial $fatal(1, "Byte launches require HOST_DUTY_CLOCK");
`endif
        end
    endgenerate

    // Capture the module's pre-edge state and hold until phase1 bookkeeping.
    // The normal sample is base +5 ns. The delayed-clock candidate homes the
    // related sample clock to base +6.5 ns (+5.5 ns after physical link rise).
    // Both offsets remain fixed in system-clock time, independent of Q.
    logic sampled_h2c_ready, sampled_c2h_valid;
    logic [7:0] sampled_c2h_data;
`ifdef HOST_PHASE_SWEEP
    always_ff @(negedge sample_clk or negedge local_rst_n) begin
`else
    always_ff @(negedge clk or negedge local_rst_n) begin
`endif
        if (!local_rst_n) begin
            sampled_h2c_ready <= 1'b0;
            sampled_c2h_valid <= 1'b0;
            sampled_c2h_data <= '0;
        end else if (phase == 2'd1 && count == 0) begin
            sampled_h2c_ready <= h2c_ready;
            sampled_c2h_valid <= c2h_valid;
            sampled_c2h_data <= c2h_data;
        end
    end

    // Local acceptance queues a word; the physical module consumes it later.
    // No combinational path from board pins to the local ready/valid interface.
    assign tx_ready = active && !tx_full;
    wire local_tx_fire = tx_valid && tx_ready;

    // Stop the clock first. A live software reset reaches the socket one
    // base clock later, clear of the last SRAM falling edge. Disarming the
    // interface still clears the pin immediately, even without a clock.
    always_ff @(posedge clk or negedge pin_enable) begin
        if (!pin_enable) link_rst_n <= 1'b0;
        else if (!rst_n) link_rst_n <= 1'b0;
        else if (local_rst_n && count == COUNT_W'(QUARTER_CYCLES - 1) &&
                 phase == 2'd2 && startup == 4'd3)
            link_rst_n <= 1'b1;
    end

    always_ff @(posedge clk or negedge local_rst_n) begin
        if (!local_rst_n) begin
            count <= '0;
            phase <= 2'd0;
            startup <= 4'd0;
            active <= 1'b0;
`ifndef HOST_DELAYED_CLOCK
            link_clk <= 1'b0;
`endif
            single_data <= '0;
            launch_valid <= 1'b0;
            launch_load <= 1'b0;
            h2c_valid <= 1'b0;
            c2h_ready <= 1'b0;
            tx_buffer <= '0;
            tx_full <= 1'b0;
            rx_data <= '0;
            rx_valid <= 1'b0;
        end else begin
            launch_load <= 1'b0;
            if (tx_valid && tx_ready) begin
                tx_buffer <= tx_data;
                tx_full <= 1'b1;
            end
            if (rx_valid && rx_ready) rx_valid <= 1'b0;

            if (count == COUNT_W'(QUARTER_CYCLES - 1)) begin
                count <= '0;
                phase <= phase + 2'd1;
                case (phase)
                    2'd0: begin
`ifndef HOST_DELAYED_CLOCK
                        link_clk <= 1'b1;
`endif
                    end
                    2'd1: begin
                        if (BYTE_LAUNCH) begin
                            // On a stall, keep all four output registers intact.
                            // A prefetched word can fill the newly freed slot
                            // on the very next local clock.
                            if (active && (!h2c_valid || sampled_h2c_ready)) begin
                                launch_valid <= tx_full;
                                if (tx_full) begin
                                    launch_load <= 1'b1;
                                    tx_full <= 1'b0;
                                end
                            end
                        end else if (active && h2c_valid && sampled_h2c_ready)
                            tx_full <= 1'b0;
                        if (active && c2h_ready && sampled_c2h_valid) begin
                            rx_data <= sampled_c2h_data;
                            rx_valid <= 1'b1;
                        end
                    end
                    2'd2: begin
`ifndef HOST_DELAYED_CLOCK
                        link_clk <= 1'b0;
`endif
                        // Four link rising edges in reset, then four cycles
                        // for module reset synchronization and return settling.
                        // Release reset at the base falling-link phase, away
                        // from capture (1 ns before the delayed physical fall,
                        // or 4.5 ns before it in the DDR duty-clock profile).
                        if (!active) begin
                            startup <= startup + 4'd1;
                            if (startup == 4'd7) active <= 1'b1;
                        end
                        if (BYTE_LAUNCH) h2c_valid <= launch_valid;
                        else begin
                            single_data <= local_tx_fire ? tx_data : tx_buffer;
                            h2c_valid <= active && (tx_full || local_tx_fire);
                        end
                        c2h_ready <= active && (!rx_valid || rx_ready);
                    end
                    default: begin end
                endcase
            end else begin
                count <= count + 1'b1;
            end
        end
    end
endmodule

`default_nettype wire
