.DEFAULT_GOAL := help

# Cache directories are outside version control. PDK_ROOT contains gf180mcuD/.
PDK_ROOT ?= $(CURDIR)/artifacts/pdk-18519922
PDK ?= gf180mcuD
PDK_COMMIT := 18519922fbe66f4bb44388c662ab9bb1daa19f53
export PDK_ROOT PDK

include verification/targets.mk
include verification/electrical/targets.mk
include hardware/targets/gf180-asic/targets.mk
include hardware/boards/targets.mk
include hardware/targets/kr260-host/targets.mk
include docs/targets.mk

.PHONY: help clone-pdk librelane-openroad librelane-klayout
help: ## List available project commands
	@awk -F ':.*## ' '/^[a-zA-Z0-9_-]+:.*## / {printf "  %-26s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

clone-pdk: ## Install the pinned GF180 PDK into PDK_ROOT
	ciel enable $(PDK_COMMIT) --pdk-root "$(PDK_ROOT)" --pdk $(PDK) --include-libraries all

librelane-openroad: ## Inspect the saved Profile-2 layout in OpenROAD
	python3 hardware/targets/gf180-asic/open_layout.py openroad --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" $(if $(RUN_TAG),--run-tag $(RUN_TAG))

librelane-klayout: ## Inspect the saved Profile-2 layout in KLayout
	python3 hardware/targets/gf180-asic/open_layout.py klayout --build "$(PROFILE2_BUILD)" --layout "$(PROFILE2_LAYOUT)" $(if $(RUN_TAG),--run-tag $(RUN_TAG))
