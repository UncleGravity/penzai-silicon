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

.PHONY: host-prepare host-review ecp5-build ecp5-image
host-prepare: ## Stage the Rev 3 polling exerciser for a motherboard with R80 removed
	python3 -B $(KR260_TOOLS)/prepare_matrix.py --directory "$(HOST_RUN)"

host-review: ## Audit the completed Vivado host implementation
	python3 -B $(KR260_TOOLS)/duty_review.py --directory "$(HOST_RUN)"

ecp5-build: ## Fit the selected ECP5 image and check all pins at 25 MHz
	python3 -B $(ECP5_TOOLS)/ecp5.py --design "$(ECP5_DESIGN)" --mhz 25 --output "$(ECP5_RUN)" --yosys "$(YOSYS)" --nextpnr "$(NEXTPNR_ECP5)"

ecp5-image: ecp5-build ## Pack and decode-check the ECP5 Profile-2 Rev 3 image
	python3 -B $(ECP5_TOOLS)/ecp5_review.py --directory "$(ECP5_RUN)"
	python3 -B $(KR260_TOOLS)/prototype.py pack-module --directory "$(ECP5_RUN)" --implementation-review "$(ECP5_RUN)/implementation-review.json" --packer "$$(command -v "$(ECPPACK)")" --unpacker "$$(command -v "$(ECPUNPACK)")"
