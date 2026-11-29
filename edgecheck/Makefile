PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

.PHONY: install lint fmt type test cov check docs-checks docker

install:
	$(PYTHON) -m pip install -e '.[dev]'

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

fmt:
	$(PYTHON) -m ruff format .
	$(PYTHON) -m ruff check --fix .

type:
	$(PYTHON) -m mypy src

test:
	$(PYTHON) -m pytest

cov:
	$(PYTHON) -m pytest --cov=edgecheck --cov-fail-under=85

check: lint type cov

docs-checks:
	$(PYTHON) -m edgecheck checks --format markdown | diff - docs/checks.md

docker:
	docker build -t edgecheck:dev .
