ASIC_TARGET := hardware/targets/gf180-asic
PROFILE2_FLOW := $(ASIC_TARGET)/profile2-fp32
PROFILE2_BUILD ?= build/asic/shohin
# A selected layout takes precedence over the initial route repairs.
PROFILE2_LAYOUT ?= $(PROFILE2_BUILD)/candidate
PROFILE2_WORKLOAD ?= q8
PROFILE2_THREADS ?= 6
PRECHECK_THREADS ?= 4
PRECHECK_WORKERS ?= 1
WS_ID ?= G803TPU0
WS_PRECHECK ?= $(CURDIR)/artifacts/precheck-1.8.3/precheck.py
WS_PDK_ROOT ?= $(PDK_ROOT)
WS_OUT ?= $(PROFILE2_BUILD)/precheck-1.8.3

.PHONY: prepare-profile2 build-profile2 eco-profile2 signoff-profile2 ir-profile2 backend-profile2 precheck-profile2

# The retained engineering layouts and the submission archive are read-only.
.PHONY: check-build-paths
prepare-profile2 build-profile2 eco-profile2 signoff-profile2 ir-profile2 backend-profile2 precheck-profile2 \
verify-gds verify-backend review-gates legacy-review-link legacy-candidate-check candidate-check electrical-power \
verify-equivalence verify-startup verify-clock-stop verify-reset-release: | check-build-paths
check-build-paths:
	@python3 -c 'import pathlib, sys; frozen = [pathlib.Path(f).resolve() for f in ("artifacts/releases", "build/asic/profile2-lean-18519922-mask05", "build/asic/shohin-v2-pipeline-banked")]; any(pathlib.Path(p).resolve().is_relative_to(root) for p in sys.argv[1:] for root in frozen) and sys.exit("Saved layout is read-only. Choose a fresh PROFILE2_BUILD.")' \
		"$(PROFILE2_BUILD)" "$(PROFILE2_LAYOUT)" "$(REVIEW_OUT)" "$(PHASE1_OUT)" "$(WS_OUT)" "$(GDS_REVIEW)"

prepare-profile2: ## Stage gated Profile-2 Rev 3 RTL and corrected GF180 models into PROFILE2_BUILD
	python3 $(PROFILE2_FLOW)/implement.py --out "$(PROFILE2_BUILD)" --prepare-only

build-profile2: ## Explore a new floorplan through global routing (independent of the frozen P4 ECO)
	python3 $(PROFILE2_FLOW)/implement.py --out "$(PROFILE2_BUILD)"

# Only the checkpoint replay needs 26Q4. Leave LibreLane and STA on the pinned shell.
P4_ROUTER_DIR ?= $(wildcard /nix/store/x59sjp6ai65pnp813na9knrdb9h8d21i-openroad-26Q4/bin)
eco-profile2: export PATH := $(if $(P4_ROUTER_DIR),$(P4_ROUTER_DIR):)$(PATH)
eco-profile2: ## Reapply the reviewed pad and return edits to the exact parent checkpoint
	python3 $(PROFILE2_FLOW)/revise.py --build "$(PROFILE2_BUILD)" --parent "$(RELEASE_ARCHIVE)/parent"
	python3 $(PROFILE2_FLOW)/refill.py --build "$(PROFILE2_BUILD)" --source "$(PROFILE2_BUILD)/protected" --out "$(PROFILE2_BUILD)/candidate"

signoff-profile2: ## Run 9-corner STA, pin and loaded pad checks, then require all electrical limits
	python3 $(PROFILE2_FLOW)/signoff.py --build "$(PROFILE2_BUILD)" --out "$(PROFILE2_LAYOUT)/signoff" --odb "$(PROFILE2_LAYOUT)/chip_top.odb" --def-file "$(PROFILE2_LAYOUT)/chip_top.def" --sdc "$(PROFILE2_LAYOUT)/chip_top.sdc" --threads "$(PROFILE2_THREADS)" --internal-only
	python3 $(PROFILE2_FLOW)/host_link_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)"
	@if grep -q '"FP32_PHASE_GATES"' "$(PROFILE2_BUILD)/resolved-config.json"; then \
		python3 $(PROFILE2_FLOW)/phase_gate_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)"; fi
	python3 $(PROFILE2_FLOW)/fanout_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PROFILE2_LAYOUT)/fanout"
	python3 $(PROFILE2_FLOW)/pad_load_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --require-clean

ir-profile2: ## Check 5-feed EM and the 3.0 V floor at 10 ps with 16 x 12 logic zones
	$(PROFILE2_FLOW)/study-python $(PROFILE2_FLOW)/transient_ir_check.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --step-ps 10 --refine-zones --workload "$(PROFILE2_WORKLOAD)" --out "$(PROFILE2_BUILD)/qualification/power/$(PROFILE2_WORKLOAD)-10ps"

backend-profile2: ## Run full GF180 backend signoff (GDS XOR, antenna, seal ring, density fill, DRC, LVS)
	python3 $(PROFILE2_FLOW)/backend_signoff.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PROFILE2_BUILD)/backend-final" --to Checker.LVS

.PHONY: precheck-reviewed
precheck-reviewed: PRECHECK_OPTIONS=--reviewed
precheck-reviewed: precheck-profile2 ## Run precheck allowing the exact reviewed GDS and stock Magic report
precheck-profile2: ## Run strict wafer.space 1x0p5 CoB precheck (zero findings)
	python3 $(PROFILE2_FLOW)/precheck_guard.py inputs "$(WS_PRECHECK)" "$(WS_PDK_ROOT)"
	mkdir -p "$(WS_OUT)/run"
	PDK_ROOT="$(WS_PDK_ROOT)" python3 "$(WS_PRECHECK)" \
		--input "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds" \
		--output "$(WS_OUT)/chip_top_$(WS_ID).gds" \
		--top chip_top --slot 1x0p5 --cob --id "$(WS_ID)" \
		--dir "$(WS_OUT)/run" --run-tag "profile2-$(WS_ID)" \
		--threads "$(PRECHECK_THREADS)" --workers "$(PRECHECK_WORKERS)"
	python3 $(PROFILE2_FLOW)/precheck_guard.py results "$(WS_OUT)/run/runs/profile2-$(WS_ID)" "$(WS_OUT)/chip_top_$(WS_ID).gds" --id "$(WS_ID)" --source "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds" $(PRECHECK_OPTIONS)

.PHONY: asic verify-gds
asic: reproduce-synth ## Rebuild P4 from its exact parent checkpoint and run extracted timing
	$(MAKE) eco-profile2
	python3 -B verification/physical/release.py --layout "$(PROFILE2_BUILD)/candidate"
	$(MAKE) signoff-profile2

.PHONY: check-half-rate reproduce-synth
check-half-rate: | check-build-paths ## Recheck die timing at 12.5 MHz using extracted parasitics
	python3 $(PROFILE2_FLOW)/slow_sta.py "$(PROFILE2_BUILD)" "$(PROFILE2_LAYOUT)" "$(PROFILE2_BUILD)/half-rate"

reproduce-synth: check-design | check-build-paths ## Rebuild the mapped netlist and compare its SHA-256
	python3 $(PROFILE2_FLOW)/implement.py --out "$(PROFILE2_BUILD)" --to Yosys.Synthesis
	python3 -B verification/physical/release.py --build "$(PROFILE2_BUILD)"

GDS_REVIEW ?= $(PROFILE2_BUILD)/qualification/physical
verify-gds: verify-backend ## Cross-check filled GDS with independent pad LVS and physical rail connectivity
	python3 -B verification/physical/direct_lvs.py --build "$(PROFILE2_BUILD)" --out "$(GDS_REVIEW)/direct"
	python3 -B verification/physical/power_pins.py "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds" "$(GDS_REVIEW)/power-pins"
	python3 -B verification/physical/extraction.py --build "$(PROFILE2_BUILD)" --out "$(GDS_REVIEW)" --pdk "$(PDK_ROOT)/$(PDK)"

.PHONY: verify-backend
verify-backend: ## Check completed decks and hashes against the five routed views
	python3 -B verification/physical/backend.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(GDS_REVIEW)/backend.json" --pdk "$(PDK_ROOT)/$(PDK)"
