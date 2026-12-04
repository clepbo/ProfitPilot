# Instructions for AI coding agents (and humans)

Read these before changing code. They apply to every contributor, human or AI.

## Source of truth

- Product: [docs/PRD.md](docs/PRD.md)
- Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), summary in [docs/ARCHITECTURE_ESSENTIALS.md](docs/ARCHITECTURE_ESSENTIALS.md)
- Work items: GitHub milestones M0 to M9 and their issues. Reference the issue number in every PR.

If a change contradicts these documents, update the document in the same PR or don't make the change.

## Non-negotiable rules

Follow the six rules in [ARCHITECTURE_ESSENTIALS.md](docs/ARCHITECTURE_ESSENTIALS.md#rules-that-are-never-broken). In short: tenant isolation via `business_id` + RLS, no revenue-as-profit, no silent data changes, no invented insights, no swallowed errors, no secrets in the repo.

Also:

- Tenant tables subclass `core.models.TenantModel`, get an RLS migration (`core.rls.enable_tenant_rls`), and workspace endpoints live under `/api/b/{business_id}/` with `@workspace(Perm.X)`. See ARCHITECTURE.md section 2.
- `backend/core/` must stay industry-neutral. Restaurant logic belongs in `backend/modules/restaurant/`.
- Never connect the app with a database role that has `BYPASSRLS` or superuser. Migrations use `DATABASE_MIGRATE_URL`.
- Never commit real customer data. Test data is synthetic (`backend/modules/restaurant/tests/fixtures/`).
- Don't disable, skip or weaken a test or a CI check to get a green build.
- New dependencies: prefer well-maintained packages, pin them through the lockfile, and avoid releases younger than a week (backend `exclude-newer`, Dependabot cooldown).

## Working locally

```sh
docker compose up --build          # web :3000, api :8000, worker, db, redis, storage
make test                          # backend (needs uv) + frontend tests
make lint                          # ruff, mypy, eslint, tsc, prettier
```

Backend without Docker: `cd backend && uv sync && uv run pytest` (needs Postgres and Redis; see `.env.example`).
Frontend: `cd frontend && npm ci && npm run dev`.

## Definition of done for a PR

- CI is green: lint, format, type check, tests, migrations check, dependency audit, secret scan, Docker builds.
- New endpoints have tests, including a test that another business cannot reach the data.
- New environment variables are documented in `.env.example` and `docs/DEPLOYMENT.md`.
- Docs updated when behaviour or architecture changes.
