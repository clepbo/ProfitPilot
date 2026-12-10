# Architecture essentials

The one-page version of [ARCHITECTURE.md](ARCHITECTURE.md). If the two ever disagree, ARCHITECTURE.md wins and this page must be fixed.

## What ProfitPilot is

A multi-tenant business intelligence platform: a business uploads Excel/CSV operational data, the platform validates and maps it, an industry module computes metrics, and the business gets dashboards and PDF/Excel reports. Restaurants are the first industry module, not the product's only purpose.

## Two layers

| Layer | Code | Knows about industries? |
|---|---|---|
| A. Shared platform | `backend/core/`, `frontend/` | **No.** Never import a module or mention restaurants here. |
| B. Industry modules | `backend/modules/<key>/` | Yes, its own industry only. Implements `modules.base.IndustryModule`. |

A business's industry (picked at onboarding, `Business.industry`) chooses its module; anything without its own module uses `modules/general`. Read profile answers only through `core.profiles.profile_answers()`.

## Stack

Django 5.2 + Django Ninja API, pandas, Pandera and DuckDB for data, Postgres 16 with row-level security, Celery + Redis for jobs, S3-compatible storage, Next.js + TypeScript + Tailwind + ECharts frontend. Docker everywhere.

## Rules that are never broken

1. **Tenant isolation.** Every tenant-owned row has `business_id`. Postgres RLS enforces it; the app's DB role has no `BYPASSRLS`. Storage keys start with `businesses/{business_id}/`. Every endpoint gets a cross-tenant test.
2. **Never present revenue as profit.** Profit metrics need cost data for at least 95% of revenue; otherwise they are shown as unavailable, with the reason. Gross profit is costed sales minus their cost.
3. **Never silently drop or modify source data.** Problems become `ValidationIssue` rows; records are flagged, not deleted.
4. **Insights only from real calculations.** No invented causes.
5. **Errors are reported, never swallowed.** Jobs end in `READY` or `FAILED` with a user-readable reason.
6. **No secrets in the repo.** Configuration comes from environment variables, documented in `.env.example`.

## Request and job flow

Browser → Next.js (Vercel) → `/api/*` rewrite → Django API (Render) → Postgres (Neon) / R2. Heavy work is queued to Celery through Redis (Render Key Value) and tracked in `Job` rows the UI polls.

Upload stages: `UPLOADED → INSPECTED → MAPPED → VALIDATED → CONFIRMED → PROCESSED → READY` (or `FAILED`).

Processing (M5): confirm starts a job that cleans the files with the validation engine, runs the module's `process()` into daily `ReportFact` rows of a `ReportRun`, and reports are computed per period at read time by the module's `report()`. Every report carries a coverage line (share of value used, rows left out).

## Environments

| | Local | Staging (until launch) |
|---|---|---|
| Web | `docker compose up` :3000 | Vercel |
| API + worker | compose :8000 | Render |
| Postgres | compose `db` | Neon |
| Redis | compose `redis` | Render Key Value |
| Files | compose `storage` (SeaweedFS) | Cloudflare R2 |
