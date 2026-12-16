// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Related sampling clock. The ordinary image starts at +5 ns with +/-2 ns
// fine adjustment. HOST_DELAYED_CLOCK automatically homes +84 steps (+1.5 ns)
// after lock, then offers +/-56 steps (+/-1 ns) around the +6.5 ns nominal.
// Fine-PS outputs start at zero phase; homing must finish before settled.
// Its independent CLKOUT1 launch rising edge stays at base +1 ns throughout.
// HOST_DUTY_CLOCK adds an independent +4 ns launch clock. Both are 50% duty.
// Phase changes require the requested buffer enable AND reset release low.
module kr260_sample_clock (
    input  wire              clk,
    input  wire              rst_n,
    input  wire              disarmed,
    input  wire              apply,
    input  wire signed [8:0] target_steps,
    output wire              sample_clk,
`ifdef HOST_DELAYED_CLOCK
    output wire              launch_clk,
`ifdef HOST_DUTY_CLOCK
    output wire              late_launch_clk,
    output wire              phase15_clk,
    output wire              phase35_clk,
`endif
`endif
    output wire              locked,
    output wire              settled,
    output wire              busy,
    output wire              fault,
    output logic signed [8:0] phase_steps
);
`ifdef HOST_DUTY_CLOCK
`ifndef HOST_DELAYED_CLOCK
    initial $fatal(1, "HOST_DUTY_CLOCK requires HOST_DELAYED_CLOCK");
`endif
`endif
`ifdef HOST_DELAYED_CLOCK
    localparam logic signed [8:0] INITIAL_STEPS = -9'sd84;
    localparam logic signed [8:0] MAX_PHASE_STEPS = 9'sd56;
    wire launch_unbuffered;
`ifdef HOST_DUTY_CLOCK
    wire late_launch_unbuffered, phase15_raw, phase35_raw;
`endif
`else
    localparam logic signed [8:0] INITIAL_STEPS = 9'sd0;
    localparam logic signed [8:0] MAX_PHASE_STEPS = 9'sd112;
`endif
    typedef enum logic [2:0] {RESET_CLOCK, WAIT_LOCK, IDLE, STEP, WAIT_STEP,
                             SETTLE, FAULT} state_t;
    state_t state;
    logic [15:0] timer;
    logic apply_d;
    logic signed [8:0] target;
    logic direction;
    (* async_reg = "true" *) logic [1:0] lock_sync;
    wire locked_raw, psdone, sample_unbuffered, feedback_unbuffered, feedback_clk;
    wire mmcm_reset = !rst_n || state == RESET_CLOCK;
    wire psen = state == STEP;
    wire request = apply && !apply_d;
    wire valid_target = target_steps >= -MAX_PHASE_STEPS && target_steps <= MAX_PHASE_STEPS;
    wire signed [8:0] next_steps = phase_steps + (direction ? 9'sd1 : -9'sd1);
    assign locked = locked_raw && lock_sync[1];
    assign settled = state == IDLE && locked;
    assign busy = state != IDLE && state != FAULT;
    assign fault = state == FAULT;

    MMCME4_ADV #(
        .CLKIN1_PERIOD(10.0), .DIVCLK_DIVIDE(1),
        .CLKFBOUT_MULT_F(10.0), .CLKOUT0_DIVIDE_F(10.0),
        .CLKOUT0_PHASE(0.0), .CLKOUT0_DUTY_CYCLE(0.5),
        .CLKOUT0_USE_FINE_PS("TRUE"), .CLKFBOUT_USE_FINE_PS("FALSE"),
`ifdef HOST_DELAYED_CLOCK
        .CLKOUT1_DIVIDE(10), .CLKOUT1_PHASE(36.0),
        .CLKOUT1_DUTY_CYCLE(0.5),
`ifdef HOST_DUTY_CLOCK
        .CLKOUT2_DIVIDE(10), .CLKOUT2_PHASE(144.0),
        .CLKOUT2_DUTY_CYCLE(0.5), .CLKOUT2_USE_FINE_PS("FALSE"),
        .CLKOUT3_DIVIDE(10), .CLKOUT3_PHASE(54.0),
        .CLKOUT3_DUTY_CYCLE(0.5), .CLKOUT3_USE_FINE_PS("FALSE"),
        .CLKOUT4_DIVIDE(10), .CLKOUT4_PHASE(126.0),
        .CLKOUT4_DUTY_CYCLE(0.5), .CLKOUT4_USE_FINE_PS("FALSE"),
`endif
        .CLKOUT1_USE_FINE_PS("FALSE"),
`endif
        .COMPENSATION("AUTO"), .STARTUP_WAIT("FALSE")
    ) mmcm (
        .CLKIN1(clk), .CLKIN2(1'b0), .CLKINSEL(1'b1),
        .CLKFBIN(feedback_clk), .CLKFBOUT(feedback_unbuffered),
        .CLKOUT0(sample_unbuffered), .LOCKED(locked_raw),
`ifdef HOST_DELAYED_CLOCK
        .CLKOUT1(launch_unbuffered),
`ifdef HOST_DUTY_CLOCK
        .CLKOUT2(late_launch_unbuffered),
        .CLKOUT3(phase15_raw), .CLKOUT4(phase35_raw),
`endif
`endif
        .PSCLK(clk), .PSEN(psen), .PSINCDEC(direction), .PSDONE(psdone),
        .DADDR(7'b0), .DCLK(clk), .DEN(1'b0), .DI(16'b0), .DWE(1'b0),
        .PWRDWN(1'b0), .RST(mmcm_reset)
    );
    BUFG feedback_buffer (.I(feedback_unbuffered), .O(feedback_clk));
    BUFG sample_buffer (.I(sample_unbuffered), .O(sample_clk));
`ifdef HOST_DELAYED_CLOCK
    BUFG launch_buffer (.I(launch_unbuffered), .O(launch_clk));
`ifdef HOST_DUTY_CLOCK
    BUFG late_launch_buffer (.I(late_launch_unbuffered), .O(late_launch_clk));
    BUFG phase15_buffer (.I(phase15_raw), .O(phase15_clk));
    BUFG phase35_buffer (.I(phase35_raw), .O(phase35_clk));
`endif
`endif

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) lock_sync <= 2'b00;
        else lock_sync <= {lock_sync[0], locked_raw};
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= RESET_CLOCK;
            timer <= '0;
            apply_d <= 1'b0;
            target <= '0;
            phase_steps <= INITIAL_STEPS;
            direction <= 1'b0;
        end else begin
            apply_d <= apply;
            if (request) begin
                // Any rejected request disarms the top through settled/fault.
                // Rehome after a fault with disarmed apply(target=0).
                if (!disarmed || !valid_target ||
                    (state != IDLE && state != FAULT) ||
                    (state == FAULT && target_steps != 0)) begin
                    state <= FAULT;
                end else if (state == FAULT) begin
                    state <= RESET_CLOCK;
                    timer <= '0;
                    target <= '0;
                    phase_steps <= INITIAL_STEPS;
                end else begin
                    target <= target_steps;
                    direction <= target_steps > phase_steps;
                    timer <= '0;
                    if (target_steps == phase_steps) state <= SETTLE;
                    else state <= STEP;
                end
            end else if (state != RESET_CLOCK && state != WAIT_LOCK &&
                         state != FAULT && !locked) begin
                state <= FAULT;
            end else begin
                case (state)
                    RESET_CLOCK: begin
                        if (timer == 16'd15) begin
                            state <= WAIT_LOCK;
                            timer <= '0;
                        end else timer <= timer + 1'b1;
                    end
                    WAIT_LOCK: begin
                        if (locked) begin
`ifdef HOST_DELAYED_CLOCK
                            // MMCM reset erased all fine shifts. Walk from
                            // relative -84 to nominal zero before arming.
                            target <= '0;
                            direction <= 1'b1;
                            state <= STEP;
`else
                            state <= SETTLE;
`endif
                            timer <= '0;
                        end else if (timer == 16'hffff) state <= FAULT;
                        else timer <= timer + 1'b1;
                    end
                    STEP: begin
                        state <= WAIT_STEP;
                        timer <= '0;
                    end
                    WAIT_STEP: begin
                        if (psdone) begin
                            phase_steps <= next_steps;
                            if (next_steps == target) state <= SETTLE;
                            else state <= STEP;
                            timer <= '0;
                        end else if (timer == 16'd63) state <= FAULT;
                        else timer <= timer + 1'b1;
                    end
                    SETTLE: begin
                        if (timer == 16'd31) state <= IDLE;
                        else timer <= timer + 1'b1;
                    end
                    default: begin end
                endcase
            end
        end
    end
endmodule

`default_nettype wire
