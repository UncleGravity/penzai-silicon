PCB_DIR = hardware/boards
KICAD_CLI ?= kicad-cli
KICAD_PYTHON ?= /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3
export KICAD_CLI

.PHONY: pcb-check pcb-power pcb-power-replay
pcb-check: pcb-placement pcb-power ## Check the P4 carrier with KiCad and review its saved electrical results

pcb-power-replay: ## Rerun all 84 P4 startup and rail fault cases in ngspice (NumPy)
	python3 -B $(PCB_DIR)/shohin/power.py --replay

pcb-power: ## Check the P4 lab setpoints and saved board results without ngspice
	python3 -B $(PCB_DIR)/shohin/power.py

.PHONY: pcb-power-check
pcb-power-check: ## Check the Shohin schematic and BOM and export a review PDF (KiCad 10)
	mkdir -p build/boards/shohin
	"$(KICAD_CLI)" sch erc --severity-all --exit-code-violations -o build/boards/shohin/erc.txt $(PCB_DIR)/shohin/shohin.kicad_sch
	"$(KICAD_CLI)" sch export netlist --format kicadxml -o build/boards/shohin/design.xml $(PCB_DIR)/shohin/shohin.kicad_sch
	python3 -B $(PCB_DIR)/shohin/verify.py build/boards/shohin/design.xml
	"$(KICAD_CLI)" sch export pdf --exclude-pdf-property-popups -o build/boards/shohin/shohin.pdf $(PCB_DIR)/shohin/shohin.kicad_sch

.PHONY: pcb-placement
pcb-placement: pcb-host ## Check Shohin board DRC, connectivity and schematic parity
	"$(KICAD_CLI)" pcb drc --refill-zones --schematic-parity --all-track-errors --severity-all --format json -o build/boards/shohin/placement.json $(PCB_DIR)/shohin/shohin.kicad_pcb
	python3 -B $(PCB_DIR)/shohin/verify.py --placement build/boards/shohin/placement.json

.PHONY: pcb-host
pcb-host: pcb-power-check ## Trace the buffered host paths between the KR260 and the Shohin socket
	python3 -B $(PCB_DIR)/shohin/host.py

# Archived fixed-supply fixtures.
.PHONY: pcb-legacy-check pcb-legacy-baseline pcb-legacy-sim pcb-legacy-review pcb-legacy-assembly
pcb-legacy-check: ## Run native electrical, parity, socket and population checks on the fixed 3.3 V pair
	python3 -B $(PCB_DIR)/check.py

pcb-legacy-baseline: ## Require the exact reviewed native boards and complete native endpoint hashes
	python3 -B $(PCB_DIR)/check.py --baseline

pcb-legacy-sim: host-legacy-prepare ## Extract actual signal routes and compare with the retained Sherry link inputs
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/sim/link/extract.py --output build/boards/geometry
	python3 -B $(PCB_DIR)/sim/link/compare.py --host "$(HOST_RUN)"

pcb-legacy-review: pcb-legacy-check pcb-legacy-routing ## Render both schematic hierarchies
	"$(KICAD_CLI)" sch export pdf -o build/boards/checks/motherboard/schematic.pdf $(PCB_DIR)/motherboard/kr260-motherboard.kicad_sch
	"$(KICAD_CLI)" sch export pdf -o build/boards/checks/ecp5-module/schematic.pdf $(PCB_DIR)/ecp5-module/ecp5-module.kicad_sch

pcb-legacy-assembly: ## Generate a checked local fabrication, paste and PCBA draft for the 3.3 V pair
	python3 -B $(PCB_DIR)/assembly.py

.PHONY: pcb-legacy-routing
pcb-legacy-routing: ## Audit both routed layouts and the module USB differential pair
	mkdir -p build/boards/routing
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/tools/check_routing.py --board $(PCB_DIR)/motherboard/kr260-motherboard.kicad_pcb --output build/boards/routing/motherboard.json
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/tools/check_routing.py --board $(PCB_DIR)/ecp5-module/ecp5-module.kicad_pcb --output build/boards/routing/ecp5-module.json
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/tools/check_usb_geometry.py --board $(PCB_DIR)/ecp5-module/ecp5-module.kicad_pcb --output build/boards/routing/usb.json

EM_ARGS ?= --help
.PHONY: pcb-em
pcb-em: ## Prepare or review the pinned optional gerber2ems/openEMS calibration fixture
	python3 -B $(PCB_DIR)/sim/em/run.py $(EM_ARGS)

PCB_FIT_OUT ?= build/boards/mechanical
KR260_STEP ?= artifacts/boards/KR260-A02.stp
COB_PCB ?= artifacts/boards/mezzanine-1x0p5.kicad_pcb
FREECAD_PYTHON ?= /Applications/FreeCAD.app/Contents/Resources/bin/python
.PHONY: pcb-models pcb-legacy-fit
pcb-models: ## Verify the Würth STEP files or restore them from PCB_VENDOR_DIR
	python3 -B $(PCB_DIR)/tools/restore_parts.py $(if $(PCB_VENDOR_DIR),--from-dir "$(PCB_VENDOR_DIR)")

pcb-legacy-fit: pcb-models ## Check nominal mated bodies using the pinned AMD STEP and FreeCAD
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/mechanical/review_assembly.py prepare --output "$(PCB_FIT_OUT)" $(if $(KR260_STEP_ARCHIVE),--host-archive "$(KR260_STEP_ARCHIVE)",--host-step "$(KR260_STEP)")
	"$(FREECAD_PYTHON)" -B $(PCB_DIR)/mechanical/review_assembly.py check --output "$(PCB_FIT_OUT)"
	"$(FREECAD_PYTHON)" -B $(PCB_DIR)/mechanical/check_bodies.py --directory "$(PCB_FIT_OUT)"

.PHONY: pcb-legacy-link-baseline
pcb-legacy-link-baseline: pcb-legacy-sim host-legacy-review ## Compare the fresh routed host configuration and timing against the retained board/link study
	python3 -B $(PCB_DIR)/sim/link/compare.py --host "$(HOST_RUN)" --routed --summary build/boards/host-link-comparison.json

.PHONY: pcb-legacy-fit-cob
pcb-legacy-fit-cob: ## Check the selected Run 2 CoB against a completed pcb-legacy-fit assembly (COB_PCB supplies its native board)
	"$(KICAD_PYTHON)" -B $(PCB_DIR)/mechanical/prepare_cob.py --board "$(COB_PCB)" --directory "$(PCB_FIT_OUT)"
	"$(FREECAD_PYTHON)" -B $(PCB_DIR)/mechanical/check_cob.py --directory "$(PCB_FIT_OUT)"
