HOST_RUN ?= build/fpga/kr260-poll
ECP5_DESIGN ?= fp32
ECP5_RUN ?= build/fpga/ecp5-$(ECP5_DESIGN)
YOSYS ?= yosys
NEXTPNR_ECP5 ?= nextpnr-ecp5
ECPPACK ?= ecppack
ECPUNPACK ?= ecpunpack
ECP5_TOOLS = hardware/targets/ecp5-accelerator
KR260_TOOLS = hardware/targets/kr260-host
export YOWASP_CACHE_DIR ?= $(abspath build/tools/yowasp-cache)

PENZAI ?= ../penzai
SHOHIN_BRINGUP ?= build/fpga/shohin/bringup
SHOHIN_CENTERED ?= build/fpga/shohin/centered
STAGE_HOST = python3 -B hardware/boards/shohin/stage_host.py --penzai "$(PENZAI)"

.PHONY: host-prepare host-prepare-centered host-check host-legacy-prepare host-legacy-review ecp5-build ecp5-image
host-prepare: ## Stage the four-byte 12.5 MHz Shohin bridge for first tests
	$(STAGE_HOST) --profile bringup --out "$(SHOHIN_BRINGUP)"

host-prepare-centered: ## Stage the four-byte 25 MHz Shohin bridge
	$(STAGE_HOST) --profile centered --out "$(SHOHIN_CENTERED)"

host-check: ## Verify and simulate both Shohin bridge pin profiles with Icarus
	$(STAGE_HOST) --profile bringup --out "$(SHOHIN_BRINGUP)" --check
	$(STAGE_HOST) --profile centered --out "$(SHOHIN_CENTERED)" --check

host-legacy-prepare: ## Stage the historical VIO exerciser for the single-supply fixture
	python3 -B $(KR260_TOOLS)/prepare_matrix.py --directory "$(HOST_RUN)"

host-legacy-review: ## Audit the historical VIO implementation
	python3 -B $(KR260_TOOLS)/duty_review.py --directory "$(HOST_RUN)"

ecp5-build: ## Fit the selected ECP5 image and check all pins at 25 MHz
	python3 -B $(ECP5_TOOLS)/ecp5.py --design "$(ECP5_DESIGN)" --mhz 25 --output "$(ECP5_RUN)" --yosys "$(YOSYS)" --nextpnr "$(NEXTPNR_ECP5)"

ecp5-image: ecp5-build ## Pack and decode-check the ECP5 Profile-2 Rev 3 image
	python3 -B $(ECP5_TOOLS)/ecp5_review.py --directory "$(ECP5_RUN)"
	python3 -B $(KR260_TOOLS)/prototype.py pack-module --directory "$(ECP5_RUN)" --implementation-review "$(ECP5_RUN)/implementation-review.json" --packer "$$(command -v "$(ECPPACK)")" --unpacker "$$(command -v "$(ECPUNPACK)")"
