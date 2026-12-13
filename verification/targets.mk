# Portable functional verification for Profile-2 Rev 3; run from repository root.
.PHONY: test check formal formal-ingress formal-fp32-overlap formal-bank2-phase test-fp32 test-unit test-bench sim-chip sim-gate

test: check formal ## Run all portable Profile-2 Rev 3 regressions and formal proofs

check: test-unit test-fp32 test-stream test-bench ## Run unit, lint, Verilator RTL, and KR260 bench checks (no PDK)

PENZAI ?= ../penzai
TEST_OUT ?= build/tests
.PHONY: sim-bridge
sim-bridge: ## Replay Rev 3 AXI vectors through the KR260 pin bridge and powered ASIC gates
	python3 -B verification/sim/run_fp32_chip.py --bridge "$(PENZAI)" --netlist "$(GATE_NETLIST)" --output "$(TEST_OUT)"/rev3-bridge

FORMAL_OUT := build/verification/formal
formal: formal-ingress formal-fp32-overlap formal-bank2-phase formal-stream formal-return-release ## Prove ingress, bank arbitration, clock exclusion and return reset behavior

$(FORMAL_OUT):
	mkdir -p $@

.PHONY: formal-stream test-stream
formal-stream: | $(FORMAL_OUT)
	sby -f --prefix $(FORMAL_OUT)/fp32_stream verification/formal/fp32_stream.sby

test-stream: ## Check paired scaling with SRAM stalls, faults and resets
	python3 verification/sim/test_fp32_stream.py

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
	verilator --lint-only --Wall -DBEHAVIORAL_SRAM -DSYNCHRONOUS_STATE_RESET -DFP32_PHASE_GATES -DMATMUL_SINGLE_LOAD_INGRESS --top-module fp32_matmul_endpoint $(FP32_ENDPOINT_RTL)
	verilator --lint-only --Wall -Wno-PINCONNECTEMPTY -Wno-UNUSEDSIGNAL -DBEHAVIORAL_SRAM -DSYNCHRONOUS_STATE_RESET -DFP32_MATMUL_IMAGE --top-module ecp5_stream_top $(FP32_ENDPOINT_RTL) hardware/targets/gf180-asic/rtl/chip_core.sv hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv
	verilator --lint-only --Wall --top-module stream_link_host verification/stream_link_host.vlt hardware/targets/kr260-host/rtl/stream_link_host.sv
	verilator --lint-only --Wall --top-module link_test_engine hardware/targets/kr260-host/rtl/link_test_engine.sv
	python3 verification/sim/test_fp32_endpoint.py --phase-gates

test-bench: ## Test KR260 return-phase bench controls and sampler sequencing
	python3 verification/sim/run_phase_bench.py

.PHONY: test-phase-gates
test-phase-gates: test-fp32 sim-chip ## Compare with ungated RTL and test reset recovery and the shared link
	python3 verification/sim/test_phase_reset.py
	python3 verification/sim/test_fp32_endpoint.py

sim-chip: ## Simulate powered Profile-2 Rev 3 RTL chip_top (1 & 2 chips, real OCD pads + SRAMs)
	python3 verification/sim/run_fp32_chip.py --phase-gates --output "$(TEST_OUT)"/fp32-rev3-rtl-chip
	python3 verification/sim/run_fp32_chip.py --phase-gates --array 2 --output "$(TEST_OUT)"/fp32-rev3-rtl-array2

GATE_NETLIST ?= $(PROFILE2_LAYOUT)/chip_top.pnl.v
PHASE1_OUT ?= $(PROFILE2_BUILD)/qualification/gates
.PHONY: verify-equivalence verify-startup verify-reset-release verify-clock-stop
verify-equivalence: ## Compare gated RTL, mapped logic and the selected routed netlists
	python3 -B verification/formal/profile2_equivalence.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PHASE1_OUT)/equivalence"

verify-startup: ## Randomized boots, powered package resets and live Penzai bridge interruptions
	python3 -B verification/sim/fuzz_fp32_startup.py --output "$(PHASE1_OUT)/random"
	python3 -B verification/sim/run_fp32_chip.py --phase-gates --startup --output "$(PHASE1_OUT)/random/rtl"
	python3 -B verification/sim/run_fp32_chip.py --startup --netlist "$(GATE_NETLIST)" --output "$(PHASE1_OUT)/random/gate"
	python3 -B verification/sim/run_fp32_chip.py --bridge "$(PENZAI)" --bridge-recovery --netlist "$(GATE_NETLIST)" --output "$(PHASE1_OUT)/bridge"

verify-reset-release: ## Audit reset release with optional RESET_REPLAY and RESET_CHANNEL reports
	python3 -B $(PROFILE2_FLOW)/reset_timing.py --build "$(PROFILE2_BUILD)" --out "$(PHASE1_OUT)/reset/release" \
		$(if $(RESET_REPLAY),--replay "$(RESET_REPLAY)") $(if $(RESET_CHANNEL),--channel "$(RESET_CHANNEL)")

verify-clock-stop: ## Require a full final forwarded pulse on controlled reset and disable
	python3 -B $(PROFILE2_FLOW)/reset_stop.py --penzai "$(PENZAI)" --out "$(PHASE1_OUT)/reset/stop"

sim-gate: ## Simulate routed powered Profile-2 Rev 3 gate netlist (1 & 2 chips)
	python3 verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)" --output "$(TEST_OUT)"/fp32-rev3-gate-chip
	python3 verification/sim/run_fp32_chip.py --netlist "$(GATE_NETLIST)" --array 2 --output "$(TEST_OUT)"/fp32-rev3-gate-array2

SILU_OUT ?= build/verification/silu
SILICON_OUT ?= build/silicon
.PHONY: check-silu check-silu-host silicon-test
check-silu: ## Bound SiLU over [-10,10] and replay the revised segment through the RTL
	python3 -B verification/system/check_silu.py "$(SILU_OUT)"
	iverilog -g2012 -s silu_tb -o "$(SILU_OUT)/sim" hardware/ip/accelerator/core/fp32_epilogue.sv verification/sim/silu_tb.sv
	cd "$(SILU_OUT)" && vvp ./sim

check-silu-host: check-silu ## Check the same 8200 SiLU vectors in Penzai
	$(CXX) -std=c++20 -O2 -I"$(PENZAI)/runtime/include" verification/system/check_silu.cpp "$(PENZAI)/runtime/core/packing.cpp" -o "$(SILU_OUT)/check"
	"$(SILU_OUT)/check" < "$(SILU_OUT)/vectors.hex"

silicon-test: ## Rehearse the destructive scratchpad and compute diagnostic on CPU and RTL
	cmake -S verification/silicon -B "$(SILICON_OUT)" -DPENZAI="$(abspath $(PENZAI))" -DPENZAI_WITH_VERILATOR=ON
	cmake --build "$(SILICON_OUT)" --parallel 4 --target diagnose
	"$(SILICON_OUT)/diagnose" --backend cpu --march --repeat 3
	"$(SILICON_OUT)/diagnose" --backend rtl --march --repeat 3

.PHONY: benchmark-bonsai
benchmark-bonsai: ## Replay a captured 2B attention projection with and without overlap
	PENZAI_MODELS="$(abspath $(PENZAI))/models" python3 -B verification/benchmarks/run_fp32_bonsai_rtl.py

.PHONY: sim-array
sim-array: ## Run distinct jobs on every slot of 2-, 4- and 8-chip powered RTL arrays
	@set -e; for n in 2 4 8; do \
		python3 -B verification/sim/run_fp32_chip.py --phase-gates --array $$n --output "$(TEST_OUT)/array-$$n"; \
	done

REVIEW_OUT ?= $(PROFILE2_BUILD)/qualification
.PHONY: candidate-check electrical-power
candidate-check: ## Bind the selected physical, gate and channel reports and fail on open limits
	python3 -B verification/system/candidate.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --evidence "$(REVIEW_OUT)" --penzai "$(PENZAI)"

electrical-power: ## Capture and replay the loaded socket and three-stage power network
	POWER_BUILD="$(PROFILE2_BUILD)" POWER_LAYOUT="$(PROFILE2_LAYOUT)" sh verification/electrical/power/run.sh

.PHONY: review-gates review-link
review-gates: ## Run powered gates, bridge recovery and equivalence on the selected layout
	$(MAKE) sim-gate sim-bridge verify-startup verify-equivalence verify-clock-stop \
		TEST_OUT="$(REVIEW_OUT)/gates" PHASE1_OUT="$(REVIEW_OUT)/gates"

LINK_TOOLS = hardware/boards/sim/link
NATIVE_GEOMETRY ?= build/boards/geometry/native.json
RESET_CHANNEL ?= $(REVIEW_OUT)/reset/summary.json
review-link: ## Combine extracted chip and board timing with a routed Penzai FPGA build
	@test -d "$(BRIDGE_ROUTE)" && test -d "$(STOP_REPORTS)" && test -s "$(RESET_CHANNEL)" || \
		{ echo 'Set BRIDGE_ROUTE, STOP_REPORTS and RESET_CHANNEL to the matching inputs'; exit 2; }
	python3 -B $(PROFILE2_FLOW)/pad_pex.py --build "$(PROFILE2_BUILD)" --output "$(REVIEW_OUT)/pad"
	python3 -B $(LINK_TOOLS)/rev3.py --build "$(PROFILE2_BUILD)" --pad-pex "$(REVIEW_OUT)/pad" --geometry "$(NATIVE_GEOMETRY)" --output "$(REVIEW_OUT)/link"
	python3 -B hardware/targets/kr260-host/bridge_review.py "$(BRIDGE_ROUTE)" "$(REVIEW_OUT)/link" --penzai "$(PENZAI)" --defer-reset-setup
	python3 -B $(PROFILE2_FLOW)/reset_timing.py --build "$(PROFILE2_BUILD)" --channel "$(RESET_CHANNEL)" --replay "$(REVIEW_OUT)/link" --out "$(REVIEW_OUT)/reset/as-routed"
	python3 -B $(PROFILE2_FLOW)/reset_assertion.py --stop "$(REVIEW_OUT)/gates/reset/stop/stop.json" --reports "$(STOP_REPORTS)" --replay "$(REVIEW_OUT)/link" --channel "$(RESET_CHANNEL)" --release "$(REVIEW_OUT)/reset/as-routed/reset.json"
	$(MAKE) formal-return-release FORMAL_OUT="$(REVIEW_OUT)/formal"
	python3 -B $(LINK_TOOLS)/polling_timing.py "$(REVIEW_OUT)/link" --controlled-release "$(REVIEW_OUT)"
