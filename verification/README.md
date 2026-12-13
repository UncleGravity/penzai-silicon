# Verifying Shohin

To check one matrix multiply, run these commands from the repository root.
You can do this without a board, a trained model or a chip layout.

```sh
nix develop .#core
python3 -m model.example
make test-fp32
```

The [Python example](../model/example.py) computes 16 outputs.
The [endpoint test](sim/test_fp32_endpoint.py) sends the same job over the
simulated link and compares all 16 results. It also covers the other weight
formats, overlapping transfers and the optional output operations.

## Two-row engine checks

`make test-stream` exercises scaling through SRAM stalls, errors and resets.
`make formal-stream` checks ordering from a clean scaling boundary with
three-clock memory responses. Gated simulation checks the clock controls.
`make formal-fp32-overlap` proves bank exclusion and checks ownership,
response tags and in-flight requests through 20 clocks, including three
simultaneous outstanding requests on Bank 3.

## Choose the smallest check that covers your change

| Change | What to run |
| --- | --- |
| Documentation or worked example | `make check-docs` |
| Accelerator logic or model | `make test check-silu check-docs` in the core shell. `make test` combines `make check` and `make formal`. |
| Host runtime | Pair the checkout with [Penzai](../docs/workspace.md#pair-the-hardware-and-runtime). Run `make check-silu-host silicon-test` on the CPU and simulated hardware. |
| Routed logic or bridge | Choose a [GF180 layout](../hardware/targets/gf180-asic/README.md#choose-a-layout) and run `make review-gates` with the matching Penzai checkout. |
| Physical design | Follow the [GF180 guide](../hardware/targets/gf180-asic/README.md). Run the [electrical studies](electrical/README.md) and [board simulations](../hardware/boards/sim/README.md) against the same layout. |

## Commands

### Design and host tests

| Command | Coverage |
| --- | --- |
| `make check` | Unit tests, lint, the clock-gated endpoint against the numerical reference and KR260 phase controls |
| `make formal` | Prove input queue equivalence, at most one bank access per clock, no Bank 2 reads on floating-point clock edges and zero return data and `VALID` during controlled reset release |
| `make check-silu` | Bound the error in the SiLU activation and test the lookup table in hardware simulation |
| `make check-silu-host` | Check the matching Penzai C++ implementation against the same 8,200 vectors |
| `make silicon-test` | Rehearse the [first-silicon diagnostic](silicon/README.md) with the CPU reference and simulated accelerator |
| `make benchmark-bonsai` | Replay a captured workload with clock gating enabled. Requires the external GGUF model and reference capture. |

### Chip, link and physical checks

Powered simulations model the chip's power pins, pads and memory. They require
the pinned [process design kit](../nix/README.md). Gate simulations also need
the list of connected cells from a routed layout.

| Command | Coverage |
| --- | --- |
| `make test-phase-gates` | Both clock modes, reset during compute and powered simulations of one and two chips |
| `make sim-array` | Distinct concurrent jobs on 2, 4 and 8 simulated chips, with results read in reverse order |
| `make sim-gate sim-bridge` | Powered simulation of the routed chip and the Penzai AXI bridge |
| `make verify-equivalence` | Compare the gated RTL lowered by Yosys, synthesis and routed logic at every state boundary, then check the powered export |
| `make verify-startup` | Randomized RTL boots, four-state package resets at RTL and gates, then powered bridge interruptions by software reset, power-good or lock loss |
| `make verify-reset-release` | Check the external reset exception and derive a reset-channel delay budget across nine corners. Supply `RESET_REPLAY` and `RESET_CHANNEL` for the routed host and board |
| `make verify-clock-stop` | Check the last pulse and restart at all four host phases, during startup, with staggered AXI writes and with response stalls |
| `make signoff-profile2` | Static timing at nine corners, routing, antenna rules, gate enables, clock pulses, pin loads and strict electrical checks |
| `make ir-profile2 PROFILE2_WORKLOAD=q8` | Routed power screen with simultaneous compute and a 4 KiB transfer |
| `make candidate-check` | Check that the netlists, layout, polling link and reset evidence belong together. A failed pad transition fails the overall check. |
| `make verify-gds` | Supplemental flat pad and full-chip transistor comparison plus physical rail continuity |

## Picking a test

Select a compatible Penzai checkout with `PENZAI` for bridge and diagnostic
tests. Use the [workspace guide](../docs/workspace.md) to select one physical
build before testing gates. Give independent runs distinct `TEST_OUT` and
`PHASE1_OUT` directories. The [release results](../docs/project-status.md)
describe what passed and which electrical assumptions still need a bench check.

- [unit](unit) and [formal](formal) check contracts and state transitions. The bank 2 proof excludes a specific activity overlap. It cannot establish voltage.
- [sim](sim) contains endpoint, package, array, startup, power capture and bridge drivers. Clock and power fault injection covers the specified digital inputs.
- [system](system) checks agreement across implementations. [benchmarks](benchmarks) replay optional captured workloads. Store model weights and audio outside Git.
- [Arithmetic and weight reuse](benchmarks/systolic) compares arithmetic, SRAM reads, latency, routed area and current for five experimental controllers.
- [physical](physical) checks the actual filled layout. [electrical](electrical) contains transistor and distributed-network studies. Domain assumptions belong with each test.
- [silicon](silicon) uses the same client for simulation and eventual bench work.

## Recheck a relocated layout

Use revision `d52d410` for this V1 replay. The checker compares the live RTL with the stored hashes. The saved reports name the original checkout. For a local copy of the Mask 05 engineering run, keep the directory structure under `build/` and `artifacts/`. Use the matching archived Penzai sources so the FPGA build script hashes agree. In the physical shell, run the following from the repository root.

```sh
base=artifacts/releases/lean-dec9
(cd "$base" && shasum -a 256 -c SHA256SUMS)
host=$(mktemp -d)
tar -xzf "$base/penzai.tar.gz" -C "$host"
chip=build/asic/profile2-lean-18519922-mask05
python3 -B verification/system/candidate.py --replay --build "$chip" \
  --layout "$chip/candidate" --penzai "$host" \
  --evidence build/verification/lean-18519922-mask05
```

Replay reads the original location from the timing report, maps the two source roots in memory, checks file hashes and compares the result with the saved `candidate.json`. If the review contains `link/native.json`, replay verifies that saved PCB extraction against the recorded digest. This lets `make pcb-sim` refresh the live geometry independently. Replay leaves the report untouched. A new route or FPGA image needs its own review.
