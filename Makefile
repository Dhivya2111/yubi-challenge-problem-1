VENV ?= .venv

ifeq ($(OS),Windows_NT)
PYTHON ?= py -3.12
VENV_PYTHON := $(VENV)\Scripts\python.exe
else
PYTHON ?= python3.12
VENV_PYTHON := $(VENV)/bin/python
endif

.PHONY: run setup test benchmark

run: setup
	"$(VENV_PYTHON)" -B -m src.main sample_data/portfolio.json --format summary

setup:
	$(PYTHON) -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 'Python 3.12 is required')"
	$(PYTHON) -m venv "$(VENV)"
	"$(VENV_PYTHON)" -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: -r requirements.txt
	"$(VENV_PYTHON)" -m pip check

test: setup
	"$(VENV_PYTHON)" -B -m pytest -p no:cacheprovider

benchmark: setup
	"$(VENV_PYTHON)" -B -m benchmarks.run
