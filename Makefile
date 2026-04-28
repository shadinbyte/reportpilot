.PHONY: sync lint typecheck arch docs test check migrate bench

# Install locked dependencies
sync:
	uv sync --locked

# Style and static lint
lint:
	uv run ruff check . && uv run ruff format --check .

# Strict type check
typecheck:
	uv run mypy src tests scripts

# Architecture boundary check
arch:
	uv run lint-imports

# Docs and code agree on tests, counts and file paths
docs:
	uv run python scripts/check_docs.py

# Unit tests with coverage
test:
	uv run pytest --cov=reportpilot

# Everything CI runs, in CI order
check: lint typecheck arch docs test

# Apply database migrations
migrate:
	uv run alembic upgrade head

# Measure upsert speed, index effect and the N+1 fix, writes docs/benchmark.md
bench:
	uv run python scripts/benchmark.py
