CONFIG ?= $(HOME)/.config/mssql-mcp/config.toml
PORT ?= 0
unexport VIRTUAL_ENV

.PHONY: help setup install lint format test integration check run settings

help:  ## List targets
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/'

setup:  ## First-time setup: config, connection test, add to Claude Code
	uv run mssql-mcp setup --config $(CONFIG)

install:  ## Install dependencies
	uv sync

lint:  ## Lint and check formatting
	uv run ruff check src tests
	uv run ruff format --check src tests

format:  ## Format the code
	uv run ruff format src tests

test:  ## Unit tests (no server needed)
	uv run pytest -q

integration:  ## Integration tests against CONFIG (see README)
	MSSQL_MCP_TEST_CONFIG=$(CONFIG) uv run pytest -q -m integration -rs

check: lint test  ## Lint and unit tests

run:  ## Serve MCP over stdio
	uv run mssql-mcp --config $(CONFIG)

settings:  ## Open the settings page (CONFIG=..., PORT=...)
	uv run mssql-mcp settings --config $(CONFIG) --port $(PORT)
