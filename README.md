# ProfitPilot

Turn messy operational data into clear profit insight. Businesses upload Excel or CSV data, ProfitPilot validates and maps it, and an industry module turns it into dashboards and reports. Restaurant Intelligence is the first module.

## Quick start

Requirements: Docker. For running tests outside Docker: [uv](https://docs.astral.sh/uv/) and Node 22.

```sh
docker compose up --build
```

- Web: http://localhost:3000 (sign up at `/signup`, system status at `/status`)
- Emails (sign-up confirmation, password reset) are printed in the `api` container's log locally: `docker compose logs api`.
- API: http://localhost:8000/api/health, interactive docs at http://localhost:8000/api/docs

```sh
make test   # backend + frontend tests (start the stack first)
make lint   # all linters and type checks
```

## Repository

| Path | What |
|---|---|
| `backend/core/` | Shared platform (accounts, workspaces, uploads, jobs, reports) |
| `backend/modules/` | Industry modules; `restaurant/` is the first |
| `backend/config/` | Django settings, URLs, Celery |
| `frontend/` | Next.js web app |
| `docs/` | [PRD](docs/PRD.md), [architecture](docs/ARCHITECTURE.md), [essentials](docs/ARCHITECTURE_ESSENTIALS.md), [deployment](docs/DEPLOYMENT.md) |

Contributing (humans and AI agents): read [AGENTS.md](AGENTS.md).
