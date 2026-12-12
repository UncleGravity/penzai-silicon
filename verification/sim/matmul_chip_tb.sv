`timescale 1ns/1ps
`default_nettype none

// Drive the unmodified 1x0p5 package pins through powered OCD pads.
module matmul_chip_tb (
    input wire clk, rst_n,
    input wire [31:0] h2c_data, input wire h2c_valid, output wire h2c_ready,
    output wire [7:0] c2h_data, output wire c2h_valid, input wire c2h_ready,
    output wire irq
);
    supply1 vdd, dvdd;
    supply0 vss, dvss;
    wire [45:0] bidir_pad;
    wire [3:0] input_pad, analog_pad;
    assign bidir_pad[31:0] = h2c_data;
    assign bidir_pad[44] = 1'b1;
    assign input_pad = {2'b00, c2h_ready, h2c_valid};
    assign h2c_ready = bidir_pad[40];
    assign c2h_valid = bidir_pad[41];
    assign c2h_data = bidir_pad[39:32];
    assign irq = bidir_pad[43];
    chip_top chip (
        .VDD(vdd), .VSS(vss), .DVDD(dvdd), .DVSS(dvss),
        .clk_PAD(clk), .rst_n_PAD(rst_n), .input_PAD(input_pad),
        .bidir_PAD(bidir_pad), .analog_PAD(analog_pad)
    );
`ifdef CAPTURE_POWER
    reg capture = 1'b0;
    initial begin
        @(posedge capture);
        $dumpfile("burst.vcd");
        $dumpvars(0, chip);
        @(negedge capture);
        $dumpoff;
    end
`endif
    reg reset_seen = 1'b0;
    always @(negedge clk) begin
        // Functional input/output pad models each include 1 ns propagation.
        #5;
        if (rst_n === 1'b0) reset_seen = 1'b1;
        if (reset_seen) begin
            assert (bidir_pad[31:0] === h2c_data)
                else $fatal(1, "Input pads contend with host data");
            assert (bidir_pad[42] === 1'bz && bidir_pad[45] === 1'bz)
                else $fatal(1, "Reserved MISO/return-clock pads must be undriven");
            assert (c2h_valid !== 1'b1 || irq === 1'b1)
                else $fatal(1, "Response requires IRQ");
            if (rst_n === 1'b0) begin
                assert (c2h_data === 8'h00)
                    else $fatal(1, "Return data pads must drive zero in reset");
                assert ({h2c_ready, c2h_valid, irq} === 3'b000)
                    else $fatal(1, "Handshake pads must be inactive in reset");
            end
`ifndef MATMUL_GATE_CHIP
            assert (chip.bidir_CORE2PAD_OE === {2'b00, 1'b1, 1'b0, 2'b11, 8'hff, 32'd0} &&
                    chip.bidir_CORE2PAD_IE === {1'b0,1'b1,12'd0,32'hffffffff})
                else $fatal(1, "Chip pad direction mask changed");
            assert (chip.bidir_CORE2PAD_SL === 46'd0 && chip.bidir_CORE2PAD_CS === 46'd0 &&
                    chip.bidir_CORE2PAD_PU === 46'd0 && chip.bidir_CORE2PAD_PD === 46'd0)
                else $fatal(1, "Unexpected slew/input-type/pull configuration");
            if (chip.i_chip_core.core_rst_n === 1'b0)
                assert (c2h_data === 8'h00)
                    else $fatal(1, "Nonzero or floating byte before synchronized release");
`endif
        end
    end
endmodule
`default_nettype wire
