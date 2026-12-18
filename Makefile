# Bella — development workflow
#
# Dev mode runs the app in place from this repository against the .venv
# managed by uv. Installation on the machine is a separate, future concern
# (see the install notes in README.md) and deliberately not wired here yet.
#
# Usage:
#   make help                 show available targets
#   make sync                 create/update the dev environment (.venv)
#   make dev                  run the voice assistant (repo, dev env)
#   make dev ARGS="--sink X"  pass arguments through to the app
#   make ui-demo              preview the bubble/panel without the engine
#   make dev-no-visualizer    run without the visualizer window
#   make test                 offline test suite (unit + mocked end-to-end)
#   make test-live            tests against the real endpoint (.env)

VENV_PY := .venv/bin/python

.PHONY: help sync dev demo ui-demo dev-no-visualizer test test-live clean

help:
	@echo "Bella development targets:"
	@echo "  make sync                create/update the dev environment (.venv)"
	@echo "  make dev [ARGS=...]      run the voice assistant in dev mode"
	@echo "  make demo [ARGS=...]     dev mode plus the live trace panel"
	@echo "  make ui-demo             preview the bubble/panel (no engine needed)"
	@echo "  make dev-no-visualizer   run without the visualizer window"
	@echo "  make test                offline test suite"
	@echo "  make test-live           live tests against the endpoint in .env"

sync:
	uv sync --group dev

dev:
	uv run python Bella/main.py $(ARGS)

demo:
	uv run python Bella/main.py --panel $(ARGS)

ui-demo:
	uv run python Bella/src/ui/demo.py

dev-no-visualizer:
	uv run python Bella/main.py --no-visualizer $(ARGS)

test:
	uv run pytest

test-live:
	uv run pytest -m live

clean:
	rm -rf .pytest_cache Bella/**/__pycache__ Bella/__pycache__
