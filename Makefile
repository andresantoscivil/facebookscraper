.PHONY: install lint format typecheck test check demo api mcp

install:
	uv venv --python 3.12
	uv pip install -e ".[dev]"

lint:
	.venv/bin/ruff check src tests
	.venv/bin/ruff format --check src tests

format:
	.venv/bin/ruff format src tests
	.venv/bin/ruff check --fix src tests

typecheck:
	.venv/bin/mypy

test:
	.venv/bin/pytest

check: lint typecheck test

demo:
	.venv/bin/scout search --provider fake --yes --export exports/demo.csv

api:
	.venv/bin/scout api --host 0.0.0.0 --port 8000

mcp:
	.venv/bin/scout mcp

ui:
	.venv/bin/scout ui

build-exe:
	uv pip install -e ".[gui]"
	.venv/bin/pyinstaller packaging/scout_gui.spec --noconfirm
	@echo "Binary: dist/scout-gui"
