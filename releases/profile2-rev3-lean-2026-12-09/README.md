# Lean · Profile 2 Rev 3 · 9 December 2026

**Engineering hold.** See the [decision](../../docs/project-status.md) and [evidence hashes](manifest.json). The working RTL and layout use Lean. Keep the [December 7 comparison](../profile2-rev3-stagger-2026-12-07/README.md) intact. No clock, pin, ISA, SRAM size or package change is needed.

## What changed

The engine pipelines scale reads, reuses weight scales within each group and saves the second activation scale from each word. The controller accumulates reserved-field errors as it reads the descriptor. It still rejects invalid descriptors before execution. MAC and floating-point work stay in separate clock phases. The updated bank proof tracks issued and received reads, including three simultaneously outstanding requests. The power capture now contains five complete rising and falling edge pairs.

The pre-repair Lean layout met timing but 21 nets exceeded the nine-load limit, including protection diodes. The [local route repair](repair.tcl) removes 24 redundant diodes. It keeps the diode on net5153 and moves two sinks to the existing upstream buffer. Simply removing that diode failed the antenna check. No global fanout limit, load or timing constraint was relaxed.

## Reproduce the selected route

Use the pinned physical environment and the local review bundle. Run these commands from the repository root. Use a fresh output path. The archive contains design files and model inputs outside Git.

```sh
rel=releases/profile2-rev3-lean-2026-12-09
archive=artifacts/releases/lean-dec9
work=build/verification/lean-reproduction
(cd "$archive" && shasum -a 256 -c SHA256SUMS)
mkdir "$work"
mkdir "$work/input"
tar -xzf "$archive/input.tar.gz" -C "$work/input"
python3 -B hardware/targets/gf180-asic/profile2-fp32/implement.py --configure-only --out "$work/config"
python3 -B "$rel/replay.py" --input "$work/input" --build "$work/config" --out "$work/candidate"
```

The driver checks [all five input and output hashes](views.json) around one ten-thread OpenROAD pass. A fresh placement needs its own reviewed repair. The original synthesis and an independent synthesis of the adopted sources agreed byte for byte. The archived checkpoint also reproduced all five repaired views in a fresh build directory. The powered equivalence check compares all 4,437 state bits and the SRAM interfaces against the repaired netlist.

## Review boundaries

* The selected build is `build/asic/profile2-lean-dec9`. Evidence lives under `build/verification/lean-dec9`. The 19 backend stages include Magic and KLayout DRC, density, antenna, stream comparison and LVS.
* [Verification commands](../../verification/README.md) cover the gate and link replays. Keep failures from `make signoff-profile2` and `make candidate-check` visible. The two-way [power](../../verification/electrical/power/lean.md), [pad](../../verification/electrical/pads/README.md) and [package](../../verification/electrical/package/README.md) studies require separate review.
* The 40 ns clock is high for 23 ns. Route extraction gives +6.103 ns setup and +53.9 ps hold. Treating all dummy metal as grounded gives +6.042 ns and +49.1 ps. That sensitivity run does not extract each floating island.
* The [output pad](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/blob/main/docs/datasheet.rst) is `gf180mcu_ocd_io__bi_24t`. The public description focuses on the split 5 V pad and 3.3 V core. This design uses a 3.3 V pad supply. The pinned 2.97 V slow library's fastest A-to-PAD rising entry at IE=0, OE=1, SL=0 is 1.16916 ns. Its PAD limit is 1 ns. All 18 characterized digital drive settings have a minimum rise longer than 1 ns. The 87 loaded transistor simulations give 2.362–3.003 ns rises at slow and 1.103–1.353 ns at typical. Ask the library owner whether that limit applies to PAD as a driven output at 3.3 V and request a supported output limit or corrected characterization. No exception is in the SDC.
* The local precheck passed all 17 stages with the provisional eight-character ID. A separate comparison checked the text and QR polygons on five metals, the six published fill layer mappings and unchanged geometry outside the three ID cells. The first four characters name the shuttle, the last four the project. Only the wafer.space assignment can establish ownership. Verify the actual ID, QR geometry, mask mapping and file hash before any submission.

## Local evidence

The ignored bundle at `artifacts/releases/lean-dec9` contains the layout, provisional stamped copy on hold, reviewed source snapshots of both workspaces, electrical input archives, assembly drafts and a compact evidence archive. `SHA256SUMS` covers the complete bundle. Preserve these inputs with the review. The source trees contained work in progress, so Git HEAD alone does not reproduce this revision.

The full evidence root retains the failed experiments as well as the final runs. Use `candidate.json` for system checks, `outputs/hardening.json` for the two 28-case matrices, `power/qualification.json` for the primary supply results and `link-work/after-switch.json` for the installed 47 Ω reset path. `original-candidate.json` is the earlier 41.2 Ω comparison. The latter cannot qualify the current board. The supplemental `power/return-gates.json` covers both held D31 values. Two attempts stopped early. Only the complete replays at two step sizes per value count toward the voltage checks.

Penzai tests used a byte-checked source copy in the build directory so the FPGA test scripts could write temporary files without modifying the original workspace. AddressSanitizer stalled during initialization on this host. The regression uses the comparison build's sanitizers-off setting. All 46 checks passed across the C++, FPGA simulation, lint, synthesis and formal runs, including the attention proof with the Penzai-pinned Boolector solver.
