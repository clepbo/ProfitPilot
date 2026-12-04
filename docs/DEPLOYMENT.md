# Deployment (staging, until launch)

| Piece | Host | Plan |
|---|---|---|
| Web (Next.js) | Vercel | Hobby (free) |
| API (Django) | Render web service | Free (sleeps after 15 min idle) |
| Celery worker | Render background worker | Starter, about $7/month (no free plan); off until needed |
| Redis | Render Key Value | Free |
| Postgres | Neon | Free |
| Files | Cloudflare R2 | Free tier (needs a card on file) |

Secrets are typed into each host's own settings page. Never commit them and never paste them into chat or issues.

Deploys: Render and Vercel deploy `main` automatically. Render waits until GitHub checks pass (`autoDeployTrigger: checksPass` in `render.yaml`). Vercel also builds a preview for every pull request.

---

## 1. GitHub: make the repo private and protect `main` (issue #1)

1. Repository **Settings → General → Danger Zone → Change visibility → Private**.
2. **Settings → Rules → Rulesets → New branch ruleset**: target `main`; enable *Restrict deletions*, *Block force pushes*, *Require a pull request before merging* (1 approval), and *Require status checks to pass* with the check **CI passed**.

## 2. Neon (Postgres)

**Done on 2026-12-04:** project `profitpilot` (id `young-butterfly-76915638`), Postgres 16, AWS Frankfurt (next to Render's Frankfurt region), database `neondb`, with both roles below already created.

| Role | Purpose | Variable | Which connection string |
|---|---|---|---|
| `neondb_owner` | Owns the schema, runs migrations only | `DATABASE_MIGRATE_URL` | **Direct** (host without `-pooler`) |
| `profitpilot_app` | Everything the app does; cannot bypass RLS | `DATABASE_URL` | **Pooled** (host contains `-pooler`) |

To get the strings: Neon console → project `profitpilot` → **Connect**, pick the role, toggle *Connection pooling* as in the table. `profitpilot_app` was created with a random password nobody has seen, so first use **Branches → main → Roles → profitpilot_app → Reset password** and copy the new string straight into Render.

How `profitpilot_app` was created (for re-creating it on a new branch or project). Use SQL, not the console: console-created roles join `neon_superuser`, which can bypass row-level security.

```sql
CREATE ROLE profitpilot_app LOGIN PASSWORD '<long random password>'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE neondb TO profitpilot_app;
GRANT USAGE ON SCHEMA public TO profitpilot_app;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO profitpilot_app;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO profitpilot_app;
```

Every deploy runs `manage.py check_db_role` and fails on purpose if `DATABASE_URL` points at a role that can bypass RLS.

## 3. Cloudflare R2 (files)

1. **R2 → Create bucket** `profitpilot-staging` (no public access).
2. **R2 → Manage API tokens → Create API token**: *Object Read & Write*, limited to that bucket.
3. Note the S3 endpoint `https://<account id>.r2.cloudflarestorage.com`, the access key ID and the secret.

## 4. Render (API, Redis, worker)

1. **New → Blueprint**, connect the GitHub repo, and pick `render.yaml`. It creates `profitpilot-api` and `profitpilot-redis`.
2. When asked, enter:

   | Variable | Value |
   |---|---|
   | `DJANGO_SECRET_KEY` | output of `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
   | `DJANGO_CSRF_TRUSTED_ORIGINS` | every site URL that calls the API, comma-separated: the Vercel production URL and the staging branch URL, e.g. `https://profitpilot.vercel.app,https://profitpilot-git-staging-<team>.vercel.app`. Sign-in fails with "Your session expired" if the site's URL is missing. |
   | `FRONTEND_URL` | the site URL that links in emails should open, e.g. `https://profitpilot.vercel.app` |
   | `EMAIL_URL` | SMTP connection string from step 6 |
   | `DEFAULT_FROM_EMAIL` | e.g. `ProfitPilot <no-reply@yourdomain.com>` (domain verified in step 6) |
   | `DATABASE_URL` | Neon `profitpilot_app` pooled string (step 2) |
   | `DATABASE_MIGRATE_URL` | Neon `neondb_owner` direct string (step 2) |
   | `STORAGE_ENDPOINT_URL` | R2 endpoint (step 3.3) |
   | `STORAGE_BUCKET` | `profitpilot-staging` |
   | `STORAGE_ACCESS_KEY_ID` / `STORAGE_SECRET_ACCESS_KEY` | R2 token (step 3.3) |

3. After the first deploy, `https://<service>.onrender.com/api/health/ready` should return `"status": "ok"`.
4. Worker: uncomment the `profitpilot-worker` block in `render.yaml` when upload processing (M3) needs it in staging. It costs about $7/month.

## 5. Vercel (web)

1. **Add New → Project**, import the repo, set **Root Directory** to `frontend`.
2. Environment variable `BACKEND_URL` = your Render API URL, e.g. `https://profitpilot-api.onrender.com`.
3. Deploy, then open `/status` on the Vercel URL: it should say *All systems running*.

## 6. Email (sign-up, password reset, invites)

The API refuses to start in production without `EMAIL_URL`, because sign-up and password reset depend on email.

1. Create an account with any transactional email provider that offers SMTP (Resend and Brevo both have free tiers).
2. Verify your sending domain there (it gives you DNS records to add). Until you own a domain, most providers only deliver to your own address, which is enough for testing.
3. Create SMTP credentials and build the connection string: `smtp+tls://<user>:<password>@<host>:587`. Put it in Render as `EMAIL_URL`; never commit it.
4. Keep `EMAIL_HOURLY_LIMIT` below the provider's free allowance (default 100 per hour). When the cap is hit, emails stop and an error is logged instead of using up the quota.
5. `EMAIL_DELIVERY=inline` sends during the request, which works without the paid worker. Switch to `celery` once the worker runs.

### Client IP for rate limits

Per-IP limits use the TCP peer by default (`TRUSTED_PROXY_HOPS=0`). Behind Render and Vercel that peer is a proxy, so all visitors share one IP for those limits; the per-account limits and lockouts still work. Before launch (M9), confirm how many proxies append to `X-Forwarded-For` on the live setup and set `TRUSTED_PROXY_HOPS` to exactly that number. A higher number lets callers forge their IP.

## Rotating a secret

Change it at the source (Neon, R2, or generate a new Django key), update the value in Render or Vercel, and redeploy. Rotating `DJANGO_SECRET_KEY` signs everyone out. Rotating `EMAIL_URL` credentials needs no other change.
