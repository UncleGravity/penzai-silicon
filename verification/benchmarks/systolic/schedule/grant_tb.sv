// SPDX-License-Identifier: Apache-2.0
// Simulation only. For guard/fifth _44681_ is the write side of mem_valid.
// Preserve read eligibility and the write FIFO's separate drain-empty test.
wire ctrl_active = chip.\i_chip_core.matrix_fp32.banks.compute_active ;
wire fp_busy = chip.\i_chip_core.matrix_fp32.engine.scale.busy ;
wire snapshot_pending = chip.\i_chip_core.matrix_fp32.engine.pending ;
wire [3:0] compute_state = {
    chip.\i_chip_core.matrix_fp32.engine.state[3] ,
    chip.\i_chip_core.matrix_fp32.engine.state[2] ,
    chip.\i_chip_core.matrix_fp32.engine.state[1] ,
    chip.\i_chip_core.matrix_fp32.engine.state[0] };
wire fetching = (compute_state == 4 || compute_state == 5);
wire unmasked = (chip._06461_ | chip._09085_) & chip._09087_ & chip.net1995;
wire inhibit = ctrl_active && (POLICY_EXPR);
wire request = unmasked & ~inhibit;
initial force chip._09097_ = request;
integer blocked = 0;
integer total = 0;
always @(posedge clk) if (capture && rst_n) begin
    if (ctrl_active && unmasked) begin
        total = total + 1;
        if (inhibit) blocked = blocked + 1;
    end
    assert (chip._09097_ === request) else $fatal(1, "Schedule mismatch");
    if (ctrl_active && fp_busy && (compute_state != 0))
        assert (fetching == chip.\i_chip_core.matrix_fp32.engine.run_meta )
             else $fatal(1, "Metadata decode mismatch");
end
always @(negedge capture) $display("ELIGIBILITY %d %d",total,blocked);
