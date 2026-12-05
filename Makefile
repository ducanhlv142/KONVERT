.PHONY: up down test lint fmt dev-api dev-worker dev-web

up:        ## Build and start everything
	docker compose up --build

down:
	docker compose down

test:      ## Backend + frontend unit tests (needs redis-server on PATH, or set KONVERT_TEST_REDIS_URL)
	uv run pytest -q
	pnpm --filter web test

lint:
	uv run ruff check . && uv run ruff format --check . && uv run mypy core apps worker plugins
	pnpm --filter web typecheck && pnpm --filter web lint

fmt:
	uv run ruff format . && uv run ruff check . --fix

# Local development without Docker (needs a Redis on localhost:6379)
dev-api:
	PYTHONPATH=. uv run alembic upgrade head && PYTHONPATH=. uv run uvicorn apps.api.main:app --reload
dev-worker:
	PYTHONPATH=. uv run celery -A worker.celery_app worker -B -l info
dev-web:
	pnpm --filter web dev
