PCB_DIR = hardware/boards
KICAD_CLI ?= kicad-cli
export KICAD_CLI

.PHONY: pcb-check pcb-power pcb-power-replay
pcb-check: pcb-placement pcb-power pcb-link ## Check the P4 carrier with KiCad and review its saved electrical results

pcb-power-replay: pcb-power ## Run startup, skew, shutdown and feedback screens (NumPy, ngspice)
	python3 -B $(PCB_DIR)/shohin/power.py --replay
	python3 -B verification/boards/power/replay.py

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

.PHONY: pcb-link pcb-link-replay pcb-host-replay pcb-workload pcb-fit pcb-models
pcb-link: check-design ## Audit both saved P4 link profiles against all 44 active lane assignments
	python3 -B -m verification.boards.signal.screen

pcb-link-replay: pcb-link ## Recompose both profiles and verify the archived firmware (local studies)
	bash verification/boards/signal/replay.sh

pcb-host-replay: pcb-link ## Rerun host channel simulations (local models, KiCad, ngspice)
	bash verification/boards/signal/replay.sh --host

pcb-workload: pcb-link ## Replay public stress or CAPTURE=... against RTL (Verilator, NumPy)
	python3 -B -m verification.boards.workload.replay $(if $(CAPTURE),"$(CAPTURE)") $(if $(LINK_STUDY),--link "$(LINK_STUDY)")

pcb-models: ## Verify the Würth STEP files or restore them from PCB_VENDOR_DIR
	python3 -B $(PCB_DIR)/tools/restore_parts.py $(if $(PCB_VENDOR_DIR),--from-dir "$(PCB_VENDOR_DIR)")

pcb-fit: pcb-models ## Recheck mated CoB, headers, ribbon and clearances (local models, Mac)
	bash verification/boards/mechanical/fit.sh

.PHONY: pcb-order pcb-order-hand-fit-u11 pcb-stock pcb-fixtures
pcb-order: pcb-check pcb-dfm ## Export and verify Gerbers, drill, stencil, BOM and placements locally
	python3 -B -m verification.boards.manufacturing.export

pcb-order-hand-fit-u11: pcb-check pcb-dfm ## Separate package for fitting exact U11 by hand before power
	python3 -B -m verification.boards.manufacturing.export --hand-fit-u11

BOARDS ?= 3
pcb-stock: pcb-power ## Look up public JLCPCB codes for BOARDS assemblies (online)
	python3 -B verification/boards/manufacturing/stock.py --boards "$(BOARDS)" $(if $(filter 1,$(HAND_FIT_U11)),--hand-fit-u11)

pcb-fixtures: ## Restore historical control boards under build/ from Git
	@set -e; dst=build/boards/fixtures; mkdir -p build/boards; \
	test ! -e "$$dst" || { echo "Keep existing $$dst. Use a clean build to restore."; exit 1; }; \
	tmp=$$(mktemp -d build/boards/restore.XXXXXXXX); \
	git archive -o "$$tmp/fixtures.tar" a2ead43ae4b5fec66944528ecd454c12192cba16 -- hardware/boards; \
	tar -xf "$$tmp/fixtures.tar" -C "$$tmp"; mv "$$tmp/hardware/boards" "$$dst"; \
	rm "$$tmp/fixtures.tar"; rmdir "$$tmp/hardware" "$$tmp"

.PHONY: pcb-dfm
pcb-dfm: ## Check the Shohin carrier against fresh KiCad manufacturing plots (Shapely 2)
	python3 -B -m verification.boards.manufacturing.dfm
