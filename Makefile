# Common tasks. Everything also works without make; see README.md.
.PHONY: up down logs test test-backend test-frontend lint

up:            ## Start the whole stack (web, api, worker, db, redis, storage)
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

test: test-backend test-frontend

# Runs on your machine against the compose database (needs uv installed).
# Tests need a role that may create the throwaway test database, so they run
# as the schema owner rather than the restricted app role.
test-backend:
	cd backend && DJANGO_ENV=test DATABASE_URL=postgres://profitpilot:profitpilot@localhost:5432/profitpilot \
	  REDIS_URL=redis://localhost:6379/0 uv run pytest

test-frontend:
	cd frontend && npm ci && npm test

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy .
	cd frontend && npm run lint && npm run typecheck && npm run format:check
