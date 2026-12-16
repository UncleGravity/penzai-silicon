.PHONY: electrical-power power-check power-smoke power-full
power-check: ## Check saved split-supply margins and any local evidence
	python3 -B verification/electrical/power/screen.py

electrical-power: power-check ## Test the power and package models, including ngspice
	python3 -B verification/electrical/power/test_power.py
	python3 -B verification/electrical/package/test_study.py

power-smoke power-full: ## Replay 2 limiting or all 26 scheduling cases with the private studies
	python3 -Bu verification/electrical/power/schedule.py $(@:power-%=%)
