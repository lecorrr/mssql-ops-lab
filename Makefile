.DEFAULT_GOAL := help
.PHONY: help lint test check

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and pytest plugins ahead of
# the virtual environment's.
unexport PYTHONPATH

help:
	@echo "check      lint and test, without the lab"

lint:
	uv run --locked ruff format --check .
	uv run --locked ruff check .
	uv run --locked mypy

test:
	uv run --locked pytest -n auto tests/unit

check: lint test
