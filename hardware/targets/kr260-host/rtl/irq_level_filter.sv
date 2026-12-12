// SPDX-License-Identifier: Apache-2.0
`default_nettype none

// Optional host-side notification filter; not connected to the current host top.
// rst_n must be synchronous to clk. Both asserted and deasserted levels require
// STABLE_SAMPLES consecutive synchronized samples before irq_level changes.
module irq_level_filter #(
    parameter integer STABLE_SAMPLES = 3
) (
    input wire clk,
    input wire rst_n,
    input wire irq_async,
    output logic irq_level
);
    timeunit 1ns;
    timeprecision 1ps;
    localparam integer COUNT_WIDTH = $clog2(STABLE_SAMPLES) > 0 ?
                                    $clog2(STABLE_SAMPLES) : 1;
    localparam logic [COUNT_WIDTH-1:0] LAST_COUNT = COUNT_WIDTH'(STABLE_SAMPLES - 1);
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) logic [1:0] sync_ff;
    logic [COUNT_WIDTH-1:0] count;

    initial begin
        if (STABLE_SAMPLES < 2)
            $fatal(1, "irq_level_filter requires STABLE_SAMPLES >= 2");
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            sync_ff <= 2'b00;
            count <= '0;
            irq_level <= 1'b0;
        end else begin
            sync_ff <= {sync_ff[0], irq_async};
            if (sync_ff[1] == irq_level) begin
                count <= '0;
            end else if (count == LAST_COUNT) begin
                irq_level <= sync_ff[1];
                count <= '0;
            end else begin
                count <= count + 1'b1;
            end
        end
    end
endmodule

`default_nettype wire
