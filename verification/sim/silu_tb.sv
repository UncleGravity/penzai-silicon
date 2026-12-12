module silu_tb;
    reg clk = 0, rst_n = 0, v = 0;
    wire valid;
    wire [31:0] y;
    reg [31:0] x, expected;
    integer f, n = 0;
    always #5 clk = ~clk;

    fp32_epilogue dut (
        .clk(clk), .rst_n(rst_n), .act_in_valid(v), .act_mode(2'd2),
        .act_in_lane(4'd0), .act_in_data(x), .act_out_valid(valid), .act_out_data(y),
        .rq_max_abs(31'd0), .rq_y_in(32'd0), .rq_cfg_zero(1'b0),
        .rq_cfg_max_exp(8'd0), .rq_cfg_recip(11'd0)
    );

    initial begin
        #10; rst_n = 1;
        f = $fopen("vectors.hex", "r");
        if (!f) $fatal;
        while ($fscanf(f, "%h %h", x, expected) == 2) begin
            v = 1; #10; v = 0; #10;
            if (valid !== 1 || y !== expected)
                $fatal(1, "input %h output %h expected %h", x, y, expected);
            n = n + 1;
        end
        if (n != 8200) $fatal;
        $display("PASS %d SiLU RTL outputs", n);
        $finish;
    end
endmodule
