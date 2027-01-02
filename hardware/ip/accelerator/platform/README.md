# Inside the Shohin endpoint

[The endpoint](fp32_matmul_endpoint.sv) connects the host link to the
[compute engine](../README.md) and 16 KiB of local memory. Both the GF180 chip
and the ECP5 prototype use this interface.

1. **Receive a command.** The [link receiver](link_frontend.sv) handles reset
   release, buffers two incoming 32-bit words and registers `READY`. Before
   memory changes hands it withdraws `READY` and empties the queue. Follow the
   [reset sequence](../../../../docs/spec/physical-link.md) of four clocks in
   reset and four settling clocks before sending data.
2. **Choose who gets the next memory access.** The [bank arbiter](fp32_bank_arbiter.sv)
   selects at most one bank per clock. During a tile, the engine owns the
   active weight bank (0 or 1), the inputs and scales (2) and the sums (3).
   The host can use the other weight bank. A round-robin selector gives each
   bank with a pending request a turn.
3. **Read or write a word.** The [scratchpad](matmul_scratchpad.sv) has four
   4 KiB banks. It launches requests and captures read data on falling clock
   edges. Reset clears outstanding requests and leaves the memory contents
   alone. Load any values the next job will read.

The [GF180 chip](../../../targets/gf180-asic/rtl/chip_top.sv) uses sixteen
SRAM blocks. Clock gates let idle circuits hold their state. For example,
single-row work leaves the second row of integer lanes idle. The floating-point
accumulators are clocked in groups of four words.
The [KR260 bridge](../../../targets/kr260-host/README.md) drives the other end of the link.
The separate [ECP5 fixture](../../../targets/ecp5-accelerator/README.md) uses inferred FPGA memory and one shared clock. Its power pinout is incompatible with the Shohin carrier.
