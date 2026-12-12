# First-silicon diagnostic

Use the same Penzai wire client with two simulated backends before taking a board to the bench. From the repository root, with CMake, a C++20 toolchain and Verilator available, run

```sh
make silicon-test PENZAI=../penzai
build/silicon/diagnose --backend rtl --march --repeat 10 --dwell-ms 10
```

The command defaults to the CPU reference. A real run **overwrites the entire scratchpad and resets the endpoint**. It never programs an FPGA or chooses a safe supply or clock. Build on the deployment target with the matching Penzai Linux hardware support. Complete the [fixture and isolation checks](../../hardware/boards/bringup.md) before explicitly selecting `--backend kr260`. The physical switch cannot be read by the software. Use exclusive access to the bridge.

1. Reset and verify Rev 3 identity, memory size, tile limits and capabilities.
2. Walk a one and a zero through the data word. Fill all four banks with address-dependent data before reading back in reverse burst order. Optional `--dwell-ms N` sleeps on the host between write and read. Simulated waiting does not model physical retention.
3. Optional `--march` runs word-oriented March C− on all 4,096 words. This can take many host transactions.
4. Repeat known-answer jobs across 16 lanes and the five encodings, using exactly representable scale factors and alternating weight banks. Check ReLU and SiLU. Check a K=64 job with distinct scales in the two groups, then accumulate onto the existing result. Verify INFO again. On hardware, inspect link status, issue software disarm and check its readback before reporting success. Repetitions never re-arm the socket.

Save stdout and stderr with board, die, firmware, voltage and clock details. Expect one JSON record with `pass=true` and exit status zero. A mismatch reports the first differing byte and its address. Transport errors are on stderr. A bad command line exits 2. Stop at the first failure. A passing diagnostic does not establish analog margin or comprehensive SRAM fault coverage.

After an interruption, physically DISARM. An MMIO bus error or process exit can bypass cleanup and the JSON report. Verify software disarm before the next ARM. The diagnostic requires the matching Penzai `WireTransport::finish()` and the single-load, clock-gated Verilator configuration.
