# First-silicon diagnostic

Run one executable against the CPU reference and the accelerator RTL before trying hardware. Use a [matching Penzai checkout](../../docs/workspace.md#pair-the-hardware-and-runtime) and run from the repository root.

```sh
nix develop .#core --command make silicon-test PENZAI=../penzai
```

This rehearses both simulations with the memory sweep and row-pair test enabled. To isolate a failure, start with a single pass and add one option at a time.

```sh
build/silicon/diagnose --backend rtl
build/silicon/diagnose --backend rtl --paired
build/silicon/diagnose --backend rtl --march --repeat 3 --dwell-ms 10
```

## What the test covers

The [three-row example](paired.py) supplies the same operands and exact expected bytes to the Python model, powered RTL and gate simulations, and this executable. CMake embeds it at build time so the board needs only the executable.

The default backend is `cpu`. The diagnostic resets the endpoint, checks INFO and exercises all four memory banks with walking bits and address patterns. It tests all five weight formats, ReLU, SiLU and accumulation with two scale groups. INFO reports **16 output columns**. It does not tell you whether the second compute row works.

- `--paired` checks three separate rows and the same 3 × 16 × 64 Q8 tile as a pair plus an odd tail. Each run must produce the same 48 distinct, exactly representable FP32 values. RTL and silicon must also report 915 SRAM word accesses for three separate jobs and 643 for the combined job. The difference is one shared weight panel and its scales. CPU counters are estimates, so the diagnostic leaves these fields at zero.
- `--march` runs word-oriented March C− on all 4,096 words. It can take many host transactions.
- `--dwell-ms N` waits on the host between memory writes and readback. This cannot simulate physical retention.
- `--repeat N` repeats the arithmetic tests without resetting or rearming.

Expect one JSON record with `pass=true` and exit status zero. A mismatch reports the failing phase, byte address and values. Save stdout and stderr alongside the die, board, firmware, supply and clock details.

## On the bench

**A real run resets the endpoint and overwrites all scratchpad memory.** Verify the [board and startup requirements](../../releases/gf180mcu/README.md) first. The single-supply motherboard is a simulation fixture. The diagnostic cannot verify the physical switch, program the FPGA or set a safe voltage or clock.

Build on the Linux deployment target with matching Penzai hardware support and `-DPENZAI_WITH_VERILATOR=OFF`. Only select `--backend kr260` with exclusive access and verified power, isolation and reset sequencing. Start at a measured 12.5 MHz with single rows. Enable `--paired` separately after confirming stable operation.

On success the hardware path checks link status and software disarm. On any failure or interruption, physically DISARM and verify software disarm before the next ARM. A bus error can bypass cleanup and the JSON report.
