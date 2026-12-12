// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module ingress_equivalence (
    input wire clk,
    input wire rst_n,
    input wire [31:0] h2c_data,
    input wire h2c_valid,
    input wire rx_ready
);
    wire ref_ready, ref_valid, ref_reset, ref_closed;
    wire dut_ready, dut_valid, dut_reset, dut_closed;
    wire [31:0] ref_data, dut_data;
    ingress_reference reference_q (
        .clk, .rst_n, .h2c_data, .h2c_valid, .rx_ready,
        .h2c_ready(ref_ready), .rx_data(ref_data), .rx_valid(ref_valid),
        .core_rst_n(ref_reset), .rx_closed(ref_closed)
    );
    link_frontend prototype_q (
        .clk, .rst_n, .h2c_data, .h2c_valid, .rx_ready,
        .h2c_ready(dut_ready), .rx_data(dut_data), .rx_valid(dut_valid),
        .core_rst_n(dut_reset), .rx_closed(dut_closed)
    );

    // Both reset styles accept this board reset sequence. After startup,
    // the host can change all inputs independently or reset mid-transfer.
    logic [1:0] reset_edges = 0;
    always_ff @(posedge clk) begin
        if (reset_edges != 3) begin
            assume (!rst_n);
            reset_edges <= reset_edges + 1'b1;
        end else begin
            assert ({ref_ready, ref_valid, ref_reset, ref_closed} ==
                    {dut_ready, dut_valid, dut_reset, dut_closed});
            if (ref_valid) assert (ref_data == dut_data);
        end
    end

    // Witness the late READY grant filling the second entry, then read both
    // words in order on successive cycles. Require differing payloads.
    wire push = ref_ready && h2c_valid;
    wire pop = ref_valid && rx_ready;
    logic [2:0] witness = 0;
    logic [31:0] first_word;
    always_ff @(posedge clk) begin
        if (reset_edges != 3 || !ref_reset) witness <= 0;
        else case (witness)
            0: if (!ref_valid && push) begin
                first_word <= h2c_data;
                witness <= 1;
            end
            1: witness <= (push && !pop && h2c_data != first_word) ? 2 : 0;
            2: witness <= (pop && !push) ? 3 : 0;
            3: witness <= (pop && !push) ? 4 : 0;
            default: witness <= 0;
        endcase
        cover (witness == 4 && !ref_valid && ref_reset);
        cover (reset_edges == 3 && ref_reset && push && pop);
        cover (witness == 2 && !rst_n);
    end
endmodule
`default_nettype wire
