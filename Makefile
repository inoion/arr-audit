# ARR Audit. Commands use the venv Python; on Windows run them in Git Bash, or run the lines by hand.
# crawl and the Wayback steps need SCRAPEOPS_API_KEY in .env; extract, review, report and verify do not.
ifeq ($(OS),Windows_NT)
PY ?= .venv/Scripts/python
else
PY ?= .venv/bin/python
endif

.PHONY: setup crawl extract review report verify clean

setup:
	python -m venv .venv
	$(PY) -m pip install -r requirements.txt

crawl:            ## needs the key; writes data/arr_audit.db and data/raw/
	$(PY) -m src.build_list
	$(PY) -m src.merge_aliases
	$(PY) -m src.run_phase3 full
	$(PY) -m src.run_phase4 retry_excluded

extract:          ## re-parse stored HTML, no network
	$(PY) -m src.run_phase3 extract
	$(PY) -m src.run_phase4 unique

review:           ## apply the review judgments and build the stats (needs the database)
	$(PY) -m src.run_phase4 review
	$(PY) -m src.phase5_judgments
	$(PY) -m src.run_phase5 unclear
	$(PY) -m src.run_phase5 stats
	$(PY) -m src.run_phase6 stats
	$(PY) -m src.run_phase7 stats
	$(PY) -m src.run_phase8 stats
	$(PY) -m src.run_phase8 companies

report:           ## charts, claims_public.csv and texts from data/exports (no key, no database)
	$(PY) -m src.run_phase8 charts
	$(PY) -m src.run_phase8 package
	$(PY) -m src.build_texts

verify:           ## recompute every headline number and run the tests (no key, no network)
	$(PY) src/verify_numbers.py
	$(PY) -m pytest -q tests

clean:
	rm -rf src/__pycache__ tests/__pycache__ .pytest_cache report/final/arr_audit_bundle.zip
