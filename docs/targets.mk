VIZ_PYTHON ?= python3

.PHONY: docs viz viz-docs check-docs
docs viz viz-docs: ## Refresh the offline guide from the model, floorplan and clock configuration
	$(VIZ_PYTHON) -B docs/viz/build_docs.py

check-docs: ## Check the example, guide data, SVG and local documentation links
	$(VIZ_PYTHON) -B docs/viz/build_docs.py --check
	$(VIZ_PYTHON) -B docs/check_links.py
