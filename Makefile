.PHONY: plan check test test-fresh metrics benchmark-rts coverage.xml coverage crap

PYTHON ?= python3
WORKERS ?= 4
SINCE ?= origin/main

plan:
	$(PYTHON) scripts/ci_gate.py --stage stage1 --since $(SINCE) --plan

check:
	$(PYTHON) scripts/ci_gate.py --stage stage1 --since $(SINCE) --workers $(WORKERS)

test:
	$(PYTHON) scripts/ci_gate.py --stage stage2 --full --workers $(WORKERS)

test-fresh:
	$(PYTHON) scripts/ci_gate.py --stage stage2 --full --workers $(WORKERS) --fresh

metrics:
	$(PYTHON) scripts/ci_gate.py --metrics

benchmark-rts:
	$(PYTHON) scripts/ci_gate.py --stage stage2 --benchmark-commits 20

coverage.xml:
	$(PYTHON) -m coverage run --source=. -m pytest
	$(PYTHON) -m coverage xml -o coverage.xml

coverage: coverage.xml

crap: coverage.xml
	$(PYTHON) crap/scripts/analyze_crap.py . --languages python --top 20
