# Run from the repository root. Only the powered and physical suites use a PDK.
.PHONY: test check formal formal-ingress formal-fp32-overlap formal-bank2-phase test-fp32 test-unit test-bench sim-chip sim-gate

test: pcb-link pcb-power check test-phase-gates formal check-silu check-docs ## Run the complete portable suite

.PHONY: check-design check-release
check-design: ## Match the RTL and physical inputs to the manufacturing record
	python3 -B verification/physical/release.py

RELEASE_ARCHIVE ?= artifacts/releases/shohin-p4-seal-2026-12-15
check-release: ## Also verify the locally held submission file and evidence archives
	python3 -B verification/physical/release.py --archive "$(RELEASE_ARCHIVE)"

check: test-unit test-fp32 test-engine test-bench ## Run unit, lint, Verilator RTL, and KR260 bench checks (no PDK)

RUNTIME := build/runtime
.PHONY: runtime test-runtime
runtime: ## Build the CPU reference, RTL simulator and diagnostic
	cmake -S runtime -B $(RUNTIME) -DCMAKE_BUILD_TYPE=Release -DSHOHIN_WITH_VERILATOR=ON -DSHOHIN_BUILD_TESTS=ON
	cmake --build $(RUNTIME) --parallel 4

test-runtime: runtime ## Exercise the native runtime, Python API and CLI
	ctest --test-dir $(RUNTIME) --no-tests=error --output-on-failure
	uv run --locked --extra export python -m unittest discover -s verification/runtime -p 'test_*.py'

ACCORD = python3 -m verification.accord

.PHONY: accord-quick accord accord-stress
accord-quick: ## Check quantization, CPU/RTL projections and Conformer execution plans
	$(ACCORD) --quick

accord: ## Run Accord proofs and runtime replays on Shohin RTL
	$(ACCORD)

accord-stress: ## Sweep more shapes and require detection of injected faults
	$(ACCORD) --controls

TEST_OUT ?= build/tests
BRIDGE_TEST = python3 -B verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)"
BRIDGE_CENTERED = --bridge "$(SHOHIN_CENTERED)/penzai" --host-rtl "$(SHOHIN_CENTERED)/penzai-silicon/$(KR260_TOOLS)/rtl"
BRIDGE_BRINGUP = --bridge "$(SHOHIN_BRINGUP)/penzai" --host-rtl "$(SHOHIN_BRINGUP)/penzai-silicon/$(KR260_TOOLS)/rtl" --half-rate

.PHONY: sim-bridge verify-bridge verify-bridge-centered verify-bridge-bringup verify-bridge-recovery
sim-bridge: host-prepare-centered ## Replay the centered 25 MHz bridge through powered ASIC gates
	$(BRIDGE_TEST) $(BRIDGE_CENTERED) --output "$(TEST_OUT)/rev3-bridge"

verify-bridge: verify-bridge-centered verify-bridge-bringup verify-bridge-recovery ## Check accumulation, startup loss and recovery at both link rates

verify-bridge-centered: sim-bridge
	python3 -B verification/sim/bridge_accumulate.py "$(TEST_OUT)/rev3-bridge" 2

verify-bridge-bringup: host-prepare
	$(BRIDGE_TEST) $(BRIDGE_BRINGUP) --output "$(TEST_OUT)/bridge-slow"
	python3 -B verification/sim/bridge_accumulate.py "$(TEST_OUT)/bridge-slow" 1
	$(BRIDGE_TEST) $(BRIDGE_BRINGUP) --bridge-recovery --output "$(TEST_OUT)/bridge-slow-recovery"

verify-bridge-recovery: host-prepare-centered | check-build-paths
	$(BRIDGE_TEST) $(BRIDGE_CENTERED) --bridge-recovery --output "$(PHASE1_OUT)/bridge"

FORMAL_OUT := build/verification/formal
formal: formal-ingress formal-fp32-overlap formal-bank2-phase formal-fetch formal-scale formal-return-release ## Prove ingress, bank ownership, operand order, gated scaling and return reset

$(FORMAL_OUT):
	mkdir -p $@

.PHONY: formal-fetch formal-scale test-engine stress
formal-fetch: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/fp32_fetch verification/formal/fp32_fetch.sby

formal-scale: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/fp32_scale verification/formal/fp32_scale.sby

test-engine: ## Check paired scaling with SRAM stalls, faults and resets
	python3 verification/sim/test_fp32_engine.py

stress: ## Replay four SRAM stall seeds and 32 randomized boots in the core shell
	python3 -B verification/sim/test_fp32_engine.py --seeds 803 131 29725 20261213
	python3 -B verification/sim/fuzz_fp32_startup.py --output "$(TEST_OUT)/random"

formal-ingress: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/ingress verification/formal/ingress_equivalence.sby

.PHONY: formal-return-release
formal-return-release: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/return_release verification/formal/return_release.sby

formal-fp32-overlap: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/fp32_bank_overlap verification/formal/fp32_bank_overlap.sby

formal-bank2-phase: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/fp32_bank2_phase verification/formal/fp32_bank2_phase.sby

FP32_ENDPOINT_RTL = \
	hardware/ip/accelerator/core/fp32_weight_unpack.sv \
	hardware/ip/accelerator/core/fp32_block_scaler.sv \
	hardware/ip/accelerator/core/fp32_epilogue.sv \
	hardware/ip/accelerator/core/fp32_matmul_engine.sv \
	hardware/ip/accelerator/core/fp32_memory_controller.sv \
	hardware/ip/accelerator/platform/link_frontend.sv \
	hardware/ip/accelerator/platform/fp32_bank_arbiter.sv \
	hardware/ip/accelerator/platform/matmul_scratchpad.sv \
	hardware/ip/accelerator/platform/fp32_matmul_endpoint.sv

test-unit: ## Run Python unit tests (Profile-2 math/wire, KR260, ECP5, and pad/IRQ reviews)
	python3 -m unittest discover -s verification/unit -p 'test_*.py'

test-fp32: ## Lint and run bit-exact Verilator tests for Profile-2 Rev 3 (5 formats + epilogue + K<=256 + ping-pong)
	verilator --lint-only --Wall -Wno-DECLFILENAME -DBEHAVIORAL_SRAM -DSYNCHRONOUS_STATE_RESET -DFP32_PHASE_GATES -DMATMUL_SINGLE_LOAD_INGRESS --top-module fp32_matmul_endpoint $(FP32_ENDPOINT_RTL)
	verilator --lint-only --Wall -Wno-DECLFILENAME -Wno-PINCONNECTEMPTY -Wno-UNUSEDSIGNAL -DBEHAVIORAL_SRAM -DSYNCHRONOUS_STATE_RESET -DFP32_MATMUL_IMAGE --top-module ecp5_stream_top $(FP32_ENDPOINT_RTL) hardware/targets/gf180-asic/rtl/chip_core.sv hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv
	verilator --lint-only --Wall --top-module stream_link_host verification/stream_link_host.vlt hardware/targets/kr260-host/rtl/stream_link_host.sv
	verilator --lint-only --Wall --top-module link_test_engine hardware/targets/kr260-host/rtl/link_test_engine.sv
	python3 verification/sim/test_fp32_endpoint.py --phase-gates

test-bench: ## Test KR260 return-phase bench controls and sampler sequencing
	python3 verification/sim/run_phase_bench.py

.PHONY: test-phase-gates
test-phase-gates: ## Compare gated and ungated RTL through resets in every engine state
	python3 verification/sim/test_phase_reset.py

sim-chip: ## Simulate single and dual chip RTL with powered pads and SRAMs
	python3 verification/sim/run_fp32_chip.py --phase-gates --output "$(TEST_OUT)"/fp32-rev3-rtl-chip
	python3 verification/sim/run_fp32_chip.py --phase-gates --array 2 --output "$(TEST_OUT)"/fp32-rev3-rtl-array2

GATE_NETLIST ?= $(PROFILE2_LAYOUT)/chip_top.pnl.v
PHASE1_OUT ?= $(PROFILE2_BUILD)/qualification/gates
.PHONY: verify-equivalence verify-startup verify-reset-release verify-clock-stop
verify-equivalence: ## Compare gated RTL, mapped logic and the selected routed netlists
	python3 -B verification/formal/profile2_equivalence.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PHASE1_OUT)/equivalence"

verify-startup: verify-bridge-recovery ## Randomized boots, powered package resets and live Penzai bridge interruptions
	python3 -B verification/sim/fuzz_fp32_startup.py --output "$(PHASE1_OUT)/random"
	python3 -B verification/sim/run_fp32_chip.py --phase-gates --startup --output "$(PHASE1_OUT)/random/rtl"
	python3 -B verification/sim/run_fp32_chip.py --startup --netlist "$(GATE_NETLIST)" --output "$(PHASE1_OUT)/random/gate"

verify-reset-release: ## Audit reset release with optional RESET_REPLAY and RESET_CHANNEL reports
	python3 -B $(PROFILE2_FLOW)/reset_timing.py --build "$(PROFILE2_BUILD)" --out "$(PHASE1_OUT)/reset/release" \
		$(if $(RESET_REPLAY),--replay "$(RESET_REPLAY)") $(if $(RESET_CHANNEL),--channel "$(RESET_CHANNEL)")

verify-clock-stop: host-prepare-centered host-prepare ## Check full final pulses on reset and disable at both rates
	python3 -B $(PROFILE2_FLOW)/reset_stop.py --profile centered --bridge "$(SHOHIN_CENTERED)/penzai" \
		--host-rtl "$(SHOHIN_CENTERED)/penzai-silicon/$(KR260_TOOLS)/rtl" --out "$(PHASE1_OUT)/reset/stop"
	python3 -B $(PROFILE2_FLOW)/reset_stop.py --profile bringup --bridge "$(SHOHIN_BRINGUP)/penzai" \
		--host-rtl "$(SHOHIN_BRINGUP)/penzai-silicon/$(KR260_TOOLS)/rtl" --out "$(PHASE1_OUT)/reset/stop-slow"

sim-gate: ## Simulate routed powered Profile-2 Rev 3 gate netlist (1 & 2 chips)
	python3 verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)" --output "$(TEST_OUT)"/fp32-rev3-gate-chip
	python3 verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)" --array 2 --output "$(TEST_OUT)"/fp32-rev3-gate-array2

SILU_OUT ?= build/verification/silu
.PHONY: check-silu check-silu-host silicon-test
check-silu: ## Bound SiLU over [-10,10] and replay the revised segment through the RTL
	python3 -B verification/system/check_silu.py "$(SILU_OUT)"
	iverilog -g2012 -s silu_tb -o "$(SILU_OUT)/sim" hardware/ip/accelerator/core/fp32_epilogue.sv verification/sim/silu_tb.sv
	cd "$(SILU_OUT)" && vvp ./sim

check-silu-host: check-silu ## Check the same 8200 SiLU vectors in the native runtime
	$(CXX) -std=c++20 -O2 -I"runtime/include" verification/system/check_silu.cpp "runtime/core/packing.cpp" -o "$(SILU_OUT)/check"
	"$(SILU_OUT)/check" < "$(SILU_OUT)/vectors.hex"

silicon-test: runtime ## Rehearse the destructive scratchpad and compute diagnostic on CPU and RTL
	"$(RUNTIME)/shohin-diagnose" --backend ref --march --repeat 3 --paired
	"$(RUNTIME)/shohin-diagnose" --backend rtl --json --march --repeat 3 --paired

.PHONY: benchmark-bonsai
benchmark-bonsai: ## Replay a captured 2B attention projection with and without overlap
	python3 -B -m verification.benchmarks.bonsai.rtl

.PHONY: sim-array verify-array
ARRAY_SIZES ?= 2 4 8
sim-array: ## Run distinct jobs on every slot of 2-, 4- and 8-chip powered RTL arrays
	@set -e; for n in $(ARRAY_SIZES); do \
		python3 -B verification/sim/run_fp32_chip.py --phase-gates --array $$n --output "$(TEST_OUT)/array-$$n"; \
	done

verify-array: sim-array ## Compare paired and serial results and activity at RTL and routed gates
	@set -e; for n in $(ARRAY_SIZES); do \
		python3 -B verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)" --array $$n --output "$(TEST_OUT)/gate-array-$$n"; \
		cmp "$(TEST_OUT)/array-$$n/array.json" "$(TEST_OUT)/gate-array-$$n/array.json"; \
	done

REVIEW_OUT ?= $(PROFILE2_BUILD)/qualification
.PHONY: restore-layout candidate-check legacy-candidate-check
restore-layout: reproduce-synth ## Prepare fresh library views and verify the archived P4 layout
	python3 -B verification/physical/release.py --archive "$(RELEASE_ARCHIVE)" --restore "$(PROFILE2_BUILD)"

candidate-check: check-release power-check ## Match P4 RTL, synthesis, route, GDS and saved power cases
	python3 -B verification/physical/release.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)"

legacy-candidate-check: legacy-input # Historical two-group board evidence only
	python3 -B verification/system/candidate.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --evidence "$(REVIEW_OUT)" --penzai "$(LEGACY_PENZAI)"

.PHONY: review-gates legacy-review-link legacy-input
legacy-input:
	@test -n "$(LEGACY_PENZAI)" && test -d "$(LEGACY_PENZAI)/fpga" || \
		{ echo 'Historical replay requires LEGACY_PENZAI pointing at the original two-group bridge archive'; exit 2; }

review-gates: ## Run powered gates, bridge recovery and equivalence on the selected layout
	$(MAKE) sim-gate verify-bridge verify-startup verify-equivalence verify-clock-stop \
		TEST_OUT="$(REVIEW_OUT)/gates" PHASE1_OUT="$(REVIEW_OUT)/gates"

LINK_TOOLS = verification/boards/legacy/link
NATIVE_GEOMETRY ?= build/boards/geometry/native.json
RESET_CHANNEL ?= $(REVIEW_OUT)/reset/summary.json
legacy-review-link: legacy-input # Historical board only. Combine extracted chip and board timing with a routed Penzai FPGA build
	@test -d "$(BRIDGE_ROUTE)" && test -d "$(STOP_REPORTS)" && test -s "$(RESET_CHANNEL)" || \
		{ echo 'Set BRIDGE_ROUTE, STOP_REPORTS and RESET_CHANNEL to the matching inputs'; exit 2; }
	python3 -B $(PROFILE2_FLOW)/pad_pex.py --build "$(PROFILE2_BUILD)" --output "$(REVIEW_OUT)/pad"
	python3 -B $(LINK_TOOLS)/rev3.py --build "$(PROFILE2_BUILD)" --pad-pex "$(REVIEW_OUT)/pad" --geometry "$(NATIVE_GEOMETRY)" --output "$(REVIEW_OUT)/link"
	python3 -B hardware/targets/kr260-host/bridge_review.py "$(BRIDGE_ROUTE)" "$(REVIEW_OUT)/link" --penzai "$(LEGACY_PENZAI)" --defer-reset-setup
	python3 -B $(PROFILE2_FLOW)/reset_timing.py --build "$(PROFILE2_BUILD)" --channel "$(RESET_CHANNEL)" --replay "$(REVIEW_OUT)/link" --out "$(REVIEW_OUT)/reset/as-routed"
	python3 -B $(PROFILE2_FLOW)/reset_assertion.py --stop "$(REVIEW_OUT)/gates/reset/stop/stop.json" --reports "$(STOP_REPORTS)" --replay "$(REVIEW_OUT)/link" --channel "$(RESET_CHANNEL)" --release "$(REVIEW_OUT)/reset/as-routed/reset.json"
	$(MAKE) formal-return-release FORMAL_OUT="$(REVIEW_OUT)/formal"
	python3 -B $(LINK_TOOLS)/polling_timing.py "$(REVIEW_OUT)/link" --controlled-release "$(REVIEW_OUT)"
