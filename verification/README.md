# Verifying Shohin

For the portable suite run `nix develop .#core --command make test` from
the repository root. For inference use `nix develop .#accord` and run
`sh verification/quickstart.sh`. Both start from source without a PDK,
board or model files.

## Choose a test

Use the core shell for hardware logic tests and the Accord shell for
inference. For Python unit tests alone, run `nix develop .#core --command make test-unit`.
The tests use NumPy and `hashlib.file_digest` (Python 3.11 or later).

| What changed? | Start here | What a pass means |
| --- | --- | --- |
| Arithmetic, packing or commands | `make test-fp32` | The Verilated endpoint returns the expected bytes for all five formats, epilogue, CRC and fault cases |
| SRAM timing or backpressure | `make test-engine` | Seeded jobs with stalls, resets, faults, paired rows and odd tails match the Python reference |
| Control logic | `make formal` | The [proof harnesses](formal) satisfy their assertions under the stated assumptions |
| Clock enables | `make test-phase-gates` | Gated and ungated simulations agree through reset at both phases in all 15 states |
| ML examples | `sh verification/quickstart.sh` | The architecture sweep, format comparison, generated WAVs, Lean schedule and RTL replay work together |
| Documentation | `make check-docs` | The example, guide data, diagram and local links agree |
| Runtime or bench software | `make test-runtime check-silu-host silicon-test` | The [diagnostic](silicon/README.md) runs on CPU and RTL, including March C− and the second compute row |
| New board | [Carrier checks](boards/README.md) and [supply replay](electrical/power/README.md) | Evidence applies only to the specified geometry, sources and load assumptions |

Use `make check` for the digital regression subset during development. The full `make test` adds the [design fingerprint](physical/release.py), gate comparisons, proofs, SiLU sweep and documentation checks. A fingerprint failure means the sources differ from the manufacturing record. Investigate it separately from a functional failure. Never regenerate expected hashes just to pass CI.

Run `make stress` before a release or after changes to memory scheduling. It expands the stall suite to four seeds and exercises 32 randomized boots. The manual GitHub workflow includes this step.

## Replaying a failure

Start with [one tile](../examples/matmul.py). The [endpoint driver](sim/test_fp32_endpoint.py) exercises the same example over the wire. For an engine failure, isolate a seed with `python3 verification/sim/test_fp32_engine.py --seeds 803`. Reduce the failure to the first mismatching word, record its inputs and expected bytes, and keep that case in the cheapest test that catches it.

The [diagnostic](silicon/diagnose.cpp) uses the same jobs for the CPU reference, RTL simulator and physical chip. Its three-row tile checks all 48 results. On RTL it also checks that pairing rows cuts SRAM accesses from 915 to 643. Measure [model quality](../research/README.md) separately from bit-exact correctness.

## What the proofs cover

- [Ingress](formal/ingress_equivalence.sv) and [return release](formal/return_release.sv) check the queue and reset behavior.
- [Bank ownership](formal/fp32_bank_overlap.sv) checks outstanding requests and response accounting. [Bank 2](formal/fp32_bank2_phase.sv) permits compute reads during scaling while restricting other accesses.
- [Operand fetch](formal/fp32_fetch.sv) and [scaling](formal/fp32_scale.sv) check ordering and retirement. Simulation separately exercises loads, faults and reset recovery. Cover traces show that the interesting cases are reachable.

## Checking inference with Accord

Run `nix develop .#accord --command make accord-quick` for a CPU/RTL comparison and Lean schedule checks. The [full suite](accord/README.md#try-it) adds hardware proofs and two-layer handoffs. These checks run separately from the portable suite.

[Compare tile sizes](benchmarks/tiling/README.md) without model files. The [speech study](../research/speech/conformer/README.md) needs private exports and recordings. [Bonsai replay](benchmarks/bonsai/README.md) needs local weights and captured tensors.

## Powered and routed tests

Use the [physical shell](../nix/README.md) and pinned PDK for powered tests. Gate checks also need a routed netlist. The [bridge guide](../hardware/targets/kr260-host/README.md) lists source-only tests. Select the [build and layout](../hardware/targets/gf180-asic/README.md#choose-a-layout) explicitly. Use separate output paths for simultaneous runs.

| Command | Coverage |
| --- | --- |
| `make sim-chip` | Real pad and SRAM models on one and two chips |
| `make sim-array` | Distinct jobs on 2, 4 and 8 chips sharing the link, read back in reverse order |
| `make verify-array` | Compare these RTL runs with the powered gates, including output hashes, cycles and second-row clock edges. Use `ARRAY_SIZES=2` for a quick run |
| `make verify-equivalence` | RTL versus mapped and routed logic at state boundaries, plus supply connectivity |
| `make verify-bridge` | KR260 AXI replay at 25 and 12.5 MHz, five-format accumulation and startup interruptions |
| `make verify-startup` | Random boots, powered RTL and gate resets, plus full-rate transaction interruptions |
| `make review-gates` | Gate simulation, both bridge suites, equivalence and stopped-clock checks |
| `make candidate-check` | Match the source, synthesized netlist, routed views, submitted layout and saved power cases to the manufacturing record |
| `make power-check` | Check the 26 saved cases and the three expected excursions, including local evidence when available |
| `make power-smoke` or `make power-full` | Regenerate the limiting pair or all 26 cases using private [solver inputs](electrical/power/README.md) |

To reuse the archived route, follow the [restore procedure](../hardware/targets/gf180-asic/README.md#choose-a-layout) with the private manufacturing bundle. The [physical review](physical/README.md) covers layout integrity. A powered simulation rebuilds the simulator for each configuration and records the compiled netlist digest. Both [KR260 profiles](../hardware/targets/kr260-host/README.md) launch the four bytes of each 32-bit write at different times within one link clock period.

## What still needs hardware

![The three-row diagnostic checks all 48 results in simulation. The routed design meets 25 MHz at nine corners. Waiting before upload raises modeled core margin from 3.2 to 29.3 mV. Hardware still needs arithmetic, timing and supply measurements.](../docs/diagrams/verification.svg)

The [supply comparison](electrical/power/README.md) uses one stress tile.
Review the [engineering limits](../docs/project-status.md) before running the
[first-silicon diagnostic](silicon/README.md) on a real board.
