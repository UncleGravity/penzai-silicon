ROOT := $(abspath ../../../../..)
PDK_ROOT ?= $(ROOT)/artifacts/pdk-18519922
REPORT_DIR := $(ROOT)/build/asic/seal-drc
PDK ?= gf180mcuD

.PHONY: all logo drc
all: drc

logo:
	python3 script/shohin.py

# Density is measured on the complete filled chip by backend-profile2.
drc: logo
	mkdir -p "$(REPORT_DIR)"
	klayout -b -zz -r "$(PDK_ROOT)/$(PDK)/libs.tech/klayout/tech/drc/gf180mcu.drc" \
		-rd input=gds/shohin-seal.gds -rd report="$(REPORT_DIR)/report.lyrdb" -rd variant=$(PDK) \
		-rd decks=all,-density,-cup > "$(REPORT_DIR)/drc.log"
	grep -F 'DRC RESULT: SUCCESS (0 violations)' "$(REPORT_DIR)/drc.log"
