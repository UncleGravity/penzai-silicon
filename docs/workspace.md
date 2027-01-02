# Working on Shohin

Run commands from the repository root. For a first look, try
`python3 -m examples.matmul` with Python 3.10+ or open the
[interactive guide](viz/index.html) locally in a browser.

## Build the runtime

With [Nix and flakes](../nix/README.md) installed, run

```sh
nix develop .#accord
make runtime
shohin info
shohin bench matmul --backend rtl --format q2 --m 1 --n 16 --k 64
```

The shell supplies the digital tools, the Lean theorem prover, uv and the two [launchers](../cli/).
`make runtime` compiles the C++ reference and the RTL simulator. Use
`nix develop .#core` for the same tools without Lean. Outside Nix, use
`cli/shohin` and `cli/accord` with your own toolchain.

## Choose a task

| Goal | Start here |
| --- | --- |
| Compare architectures, test a PyTorch layer or evaluate your own model | [Research guide](../research/README.md) |
| Understand an inference or a command-line option | [WAV walkthrough](inference.md) · [CLI](cli.md) |
| Follow one matrix tile into SRAM | [Architecture](architecture.md) · [Command format](spec/fp32-block-matmul.md) |
| Change the runtime or accelerator | [Contributing](../CONTRIBUTING.md) · [Tests and proofs](../verification/README.md) |
| Explore a floorplan through global routing | [ASIC guide](../hardware/targets/gf180-asic/README.md#explore-a-design), physical Nix shell and GF180 PDK |
| Prepare the KR260 and carrier | [FPGA profiles](../hardware/targets/kr260-host/README.md) · [First power-up](project-status.md#first-power-up) |

Use `make help` for individual targets. The public simulation and research examples
need no board, process kit or private model.

## Source map

| Directory | Responsibility |
| --- | --- |
| [research](../research/) | Model experiments, assumptions and aggregate results |
| [examples](../examples/) | Small self-contained demonstrations |
| [runtime](../runtime/) | Python model execution, C++ tiling, packing and transports |
| [hardware](../hardware/) | RTL, chip implementation, FPGA bridge and KiCad carrier |
| [verification](../verification/) | Independent reference, Accord, tests and hardware benchmarks |
| [releases](../releases/) | Manufacturing identity and checksums |

Use `build/` for generated files. Keep private inputs at their existing locations
or in `artifacts/`. Both directories are ignored by Git. The
[optional inputs](research-inputs.md) guide distinguishes source builds from
checks that require archived measurements, firmware or layouts.
