ASIC_TARGET := hardware/targets/gf180-asic
PROFILE2_FLOW := $(ASIC_TARGET)/profile2-fp32
PROFILE2_BUILD ?= build/asic/shohin-v2
# A selected layout takes precedence over the initial route repairs.
PROFILE2_LAYOUT ?= $(PROFILE2_BUILD)/$(if $(wildcard $(PROFILE2_BUILD)/candidate),candidate,eco-final)
PROFILE2_WORKLOAD ?= q8
PROFILE2_THREADS ?= 16
PRECHECK_THREADS ?= 4
PRECHECK_WORKERS ?= 1
WS_ID ?= 00000001
WS_PRECHECK ?= $(CURDIR)/artifacts/precheck-1.8.3/precheck.py
WS_PDK_ROOT ?= $(PDK_ROOT)
WS_OUT ?= $(PROFILE2_BUILD)/precheck-1.8.3

.PHONY: prepare-profile2 build-profile2 eco-profile2 signoff-profile2 ir-profile2 backend-profile2 precheck-profile2

# Refuse stale V1 overrides before a tool can replace an existing signoff report.
.PHONY: check-v2-output
prepare-profile2 build-profile2 eco-profile2 signoff-profile2 ir-profile2 backend-profile2 precheck-profile2 \
verify-gds verify-backend review-gates review-link candidate-check electrical-power \
verify-equivalence verify-startup verify-clock-stop verify-reset-release: | check-v2-output
check-v2-output:
	@python3 -c 'from pathlib import Path; import sys; frozen = Path("build/asic/profile2-lean-18519922-mask05").resolve(); any(Path(p).resolve().is_relative_to(frozen) for p in sys.argv[1:]) and sys.exit("Mask 05 is read-only. Choose a V2 output directory.")' \
		"$(PROFILE2_BUILD)" "$(PROFILE2_LAYOUT)" "$(REVIEW_OUT)" "$(PHASE1_OUT)" "$(WS_OUT)" "$(GDS_REVIEW)"

prepare-profile2: ## Stage gated Profile-2 Rev 3 RTL and corrected GF180 models into PROFILE2_BUILD
	python3 $(PROFILE2_FLOW)/implement.py --out "$(PROFILE2_BUILD)" --prepare-only

build-profile2: ## Run gated 16T LibreLane PNR for Profile-2 Rev 3 (+-corridor, 3-feed padring)
	python3 $(PROFILE2_FLOW)/implement.py --out "$(PROFILE2_BUILD)"

eco-profile2: ## Run extracted-RC electrical + hold polish pass and 9-corner STA on Profile-2 Rev 3
	python3 $(PROFILE2_FLOW)/eco_final.py --build "$(PROFILE2_BUILD)" --threads "$(PROFILE2_THREADS)"

signoff-profile2: ## Run 9-corner STA, pin and loaded pad checks, then require all electrical limits
	python3 $(PROFILE2_FLOW)/signoff.py --build "$(PROFILE2_BUILD)" --out "$(PROFILE2_LAYOUT)/signoff" --odb "$(PROFILE2_LAYOUT)/chip_top.odb" --def-file "$(PROFILE2_LAYOUT)/chip_top.def" --sdc "$(PROFILE2_LAYOUT)/chip_top.sdc" --threads "$(PROFILE2_THREADS)" --internal-only
	python3 $(PROFILE2_FLOW)/host_link_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)"
	@if grep -q '"FP32_PHASE_GATES"' "$(PROFILE2_BUILD)/resolved-config.json"; then \
		python3 $(PROFILE2_FLOW)/phase_gate_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)"; fi
	python3 $(PROFILE2_FLOW)/fanout_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PROFILE2_LAYOUT)/fanout"
	python3 $(PROFILE2_FLOW)/pad_load_review.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --require-clean

ir-profile2: ## Check 3-feed EM and the 3.0 V floor at 10 ps with 16 x 12 logic zones
	$(PROFILE2_FLOW)/study-python $(PROFILE2_FLOW)/transient_ir_check.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --step-ps 10 --refine-zones --workload "$(PROFILE2_WORKLOAD)" --out "$(PROFILE2_BUILD)/qualification/power/$(PROFILE2_WORKLOAD)-10ps"

backend-profile2: ## Run full GF180 backend signoff (GDS XOR, antenna, seal ring, density fill, DRC, LVS)
	python3 $(PROFILE2_FLOW)/backend_signoff.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(PROFILE2_BUILD)/backend-final" --to Checker.LVS

precheck-profile2: ## Run local wafer.space 1x0p5 CoB precheck (override WS_ID=<8-character-ID> for final upload)
	python3 $(PROFILE2_FLOW)/precheck_guard.py inputs "$(WS_PRECHECK)" "$(WS_PDK_ROOT)"
	mkdir -p "$(WS_OUT)/run"
	PDK_ROOT="$(WS_PDK_ROOT)" python3 "$(WS_PRECHECK)" \
		--input "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds" \
		--output "$(WS_OUT)/chip_top_$(WS_ID).gds" \
		--top chip_top --slot 1x0p5 --cob --id "$(WS_ID)" \
		--dir "$(WS_OUT)/run" --run-tag "profile2-$(WS_ID)" \
		--threads "$(PRECHECK_THREADS)" --workers "$(PRECHECK_WORKERS)"
	python3 $(PROFILE2_FLOW)/precheck_guard.py results "$(WS_OUT)/run/runs/profile2-$(WS_ID)" "$(WS_OUT)/chip_top_$(WS_ID).gds" --id "$(WS_ID)" --source "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds"

.PHONY: asic verify-gds
asic: build-profile2 ## Build a fresh layout and apply the extracted timing and routing repairs
	$(MAKE) eco-profile2

GDS_REVIEW ?= $(PROFILE2_BUILD)/qualification/physical
verify-gds: verify-backend ## Cross-check filled GDS with independent pad LVS and physical rail connectivity
	python3 -B verification/physical/direct_lvs.py --build "$(PROFILE2_BUILD)" --out "$(GDS_REVIEW)/direct"
	python3 -B verification/physical/power_pins.py "$(PROFILE2_BUILD)/backend-final/final/gds/chip_top.gds" "$(GDS_REVIEW)/power-pins"
	python3 -B verification/physical/extraction.py --build "$(PROFILE2_BUILD)" --out "$(GDS_REVIEW)" --pdk "$(PDK_ROOT)/$(PDK)"

.PHONY: verify-backend
verify-backend: ## Check completed decks and hashes against the five routed views
	python3 -B verification/physical/backend.py --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" --out "$(GDS_REVIEW)/backend.json" --pdk "$(PDK_ROOT)/$(PDK)"
