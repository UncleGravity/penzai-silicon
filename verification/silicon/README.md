# First-silicon diagnostic

From the repository root, run the diagnostic on the CPU reference and simulated accelerator before trying hardware.

```sh
nix develop .#core --command make silicon-test
```

This rehearses both simulations with the memory sweep and row-pair test enabled. To isolate a failure, start with a single pass and add one option at a time.

```sh
cli/shohin diagnose --backend rtl
cli/shohin diagnose --backend rtl --paired
cli/shohin diagnose --backend rtl --march --repeat 3 --dwell-ms 10 --json
```

## What the test covers

The [three-row example](paired.py) supplies the same operands and exact expected bytes to the Python model, powered RTL and gate simulations, and this executable. CMake embeds it at build time so the board needs only the executable.

The default backend is `ref`. Use `--backend rtl` to run the RTL. The diagnostic resets the endpoint, checks INFO and exercises all four memory banks with walking bits and address patterns. It tests all five weight formats, ReLU, SiLU and accumulation with two scale groups. INFO reports **16 output columns**. It does not tell you whether the second compute row works.

- `--paired` checks three separate rows and the same 3 × 16 × 64 Q8 tile as a pair plus an odd tail. Each run must produce the same 48 distinct, exactly representable FP32 values. RTL and silicon must also report 915 SRAM word accesses for three separate jobs and 643 for the combined job. The difference is one shared weight panel and its scales. CPU counters are estimates, so the diagnostic leaves these fields at zero.
- `--march` runs word-oriented March C− on all 4,096 words. It can take many host transactions.
- `--dwell-ms N` waits on the host between memory writes and readback. This cannot simulate physical retention.
- `--repeat N` repeats the arithmetic tests without resetting or rearming.

The command prints a short summary. Pass `--json` for one JSON record with `"pass": true` on success. The exit status is 0 on success, 1 for a failed diagnostic or missing device and 2 for invalid arguments. A mismatch reports the failing phase, byte address and values. Save stdout and stderr alongside the die, board, firmware, supply and clock details.

## On the bench

**Running on hardware resets the chip and overwrites all scratchpad memory.**
Check the [bond map and assembly](../../hardware/boards/shohin/assembly.md#hand-assembly-and-first-power)
and load the [KR260 bring-up image](../../hardware/targets/kr260-host/README.md#programming-images).
Never power Shohin from the single-supply fixture. The diagnostic cannot
verify the physical switch, program the FPGA or set a safe voltage or clock.

Build on the KR260 in the same checkout. These commands compile the executable without touching the board registers.

```sh
cmake -S runtime -B build/runtime -DSHOHIN_WITH_VERILATOR=OFF -DSHOHIN_BUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build build/runtime --parallel 2
```

Only select `--backend chip` with exclusive access and verified power, isolation and reset sequencing. Start at a measured 12.5 MHz with single rows. Enable `--paired` separately after confirming stable operation.

The [hardware driver](../../runtime/drivers/asic_kr260.cpp) verifies link status and software disarm on successful completion. A bus error can bypass cleanup and the JSON report. Follow the [shutdown and recovery sequence](../../hardware/boards/shohin/host.md#bench-checks). After a failure or interruption, keep SW1 OFF until you have cleared any pending ARM request and verified isolation. USB still powers AUX.
