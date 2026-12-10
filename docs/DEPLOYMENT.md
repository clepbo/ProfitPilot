# Deployment (staging, until launch)

| Piece | Host | Plan |
|---|---|---|
| Web (Next.js) | Vercel | Hobby (free) |
| API (Django) | Render web service | Free (sleeps after 15 min idle) |
| Celery worker | Render background worker | Starter, about $7/month (no free plan); off until needed |
| Redis | Render Key Value | Free |
| Postgres | Neon | Free |
| Files | Cloudflare R2 | Free tier (needs a card on file) |

### Cold starts on the free API plan

Render's free plan stops the API after 15 minutes without traffic; the next request waits while it starts again. What keeps that short:

- On start, gunicorn runs `manage.py startup` once in its master process before opening the port (`backend/gunicorn.conf.py`): migrations as the schema owner, the RLS role check, and `check --deploy`. One Django import instead of four, and `preload_app` shares it with the workers.
- The sign-in and sign-up pages call the API as soon as they open, so the server is waking while the person types, and they show a "waking up" note if a request takes more than a few seconds.
- `.github/workflows/keep-warm.yml` pings `/api/health` every 10 minutes so staging rarely sleeps. One always-on free service uses about 744 of Render's 750 free hours a month. GitHub can delay scheduled runs, so an occasional cold start still happens. Delete the workflow on a paid plan (Starter, about $7/month, never sleeps and has 5x the CPU).

Secrets are typed into each host's own settings page. Never commit them and never paste them into chat or issues.

## Branches and environments

| Branch | What it is | Web (Vercel) | API (Render) |
|---|---|---|---|
| `main` | Everything merged and green | Vercel "Production" target (not public yet) | none yet |
| `staging` | The testing environment | `https://profitpilot-git-staging-profit-pilot6.vercel.app` | `profitpilot-api-staging` |
| any PR | Work in progress | A preview URL per PR | none |

To put the latest `main` on staging: open a pull request from `main` into `staging` and merge it, or fast-forward `staging` (`git push origin origin/main:staging`). Render deploys `staging` once GitHub checks pass (`autoDeployTrigger: checksPass`). Vercel deploys every push.

Vercel deployments are behind Vercel Authentication (only signed-in members of the ProfitPilot team can open them) until a custom domain is added at launch.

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

0. **Turn R2 on:** Cloudflare dashboard → **R2 Object Storage** → enable it. It asks for a payment method even for the free tier.

1. **R2 → Create bucket** `profitpilot-staging` (no public access, Standard storage class: Infrequent Access has no free tier).
2. **R2 → Manage API tokens → Create API token**: *Object Read & Write*, limited to that bucket.
3. Note the S3 endpoint `https://<account id>.r2.cloudflarestorage.com`, the access key ID and the secret.
4. **Stay inside the free tier and get warned.** R2 has no hard spending cap, so set these:
   - **Billing → Billable Usage → Set Budget Alert** at **$1**. Anything above $0 means the free tier was exceeded, so this emails you as soon as projected spend leaves the free tier.
   - **R2 → `profitpilot-staging` → Settings → Object lifecycle rules**: delete objects after 30 days. Staging data is disposable and this keeps storage well under 10 GB.
   - The app keeps its own ceiling: `STORAGE_TOTAL_QUOTA_MB` (default 9216, under the 10 GB free tier) for the whole bucket and `STORAGE_BUSINESS_QUOTA_MB` (default 1024) per business. Bytes are reserved when an upload starts, so new uploads are refused before the bucket goes over. At `STORAGE_ALERT_PERCENT` (default 80%) the API logs `storage.nearly_full` and emails `OPS_ALERT_EMAILS`, at most once a day.
   - With the 30-day lifecycle rule, staging uploads older than 30 days disappear from the bucket while their rows remain (the app's usage counter then over-counts, which only errs on the safe side). Don't use that rule in production.
5. **Let browsers upload directly** (files never pass through the API). **R2 → `profitpilot-staging` → Settings → CORS policy**:

   ```json
   [
     {
       "AllowedOrigins": ["https://profitpilot-git-staging-profit-pilot6.vercel.app"],
       "AllowedMethods": ["PUT"],
       "AllowedHeaders": ["content-type"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```

   Add the production site's origin at launch. Never use `*`. Upload URLs are signed for 5 minutes and for one object, with the size and content type in the signature.

   R2 free tier, per month: 10 GB-month storage, 1 million Class A operations (writes, lists), 10 million Class B operations (reads). Egress is free.

## 4. Render (API, Redis, worker)

1. **New → Blueprint**, connect the GitHub repo, and pick `render.yaml`. It creates `profitpilot-api-staging` and `profitpilot-redis-staging`, both deploying the `staging` branch.
2. `DJANGO_CSRF_TRUSTED_ORIGINS` is already set in `render.yaml` to the staging web address (`https://profitpilot-git-staging-profit-pilot6.vercel.app`); without it the API refuses sign-in. `FRONTEND_URL` (where links in emails point) is set to the same address. When asked, enter the secrets:

   | Variable | Value |
   |---|---|
   | `DJANGO_SECRET_KEY` | output of `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
   | `EMAIL_URL` | SMTP connection string from step 6 |
   | `DEFAULT_FROM_EMAIL` | e.g. `ProfitPilot <no-reply@yourdomain.com>` (domain verified in step 6) |
   | `DATABASE_URL` | Neon `profitpilot_app` pooled string (step 2) |
   | `DATABASE_MIGRATE_URL` | Neon `neondb_owner` direct string (step 2) |
   | `STORAGE_ENDPOINT_URL` | R2 endpoint (step 3.3) |
   | `STORAGE_BUCKET` | `profitpilot-staging` |
   | `STORAGE_ACCESS_KEY_ID` / `STORAGE_SECRET_ACCESS_KEY` | R2 token (step 3.3) |
   | `OPS_ALERT_EMAILS` | where "storage nearly full" alerts go (comma-separated) |

3. After the first deploy, `https://<service>.onrender.com/api/health/ready` should return `"status": "ok"`.
4. Background jobs: staging has no worker (Render's free plan has none), so `render.yaml` sets `JOB_RUNNER=thread`: file inspection runs in a background thread of the API process and the page shows its progress. If the API restarts mid-job, the file shows "Try again". When the paid worker is added (uncomment `profitpilot-worker-staging`, about $7/month), set `JOB_RUNNER=celery` on both services.

   Upload limits (all optional): `UPLOAD_MAX_FILE_MB` (50), `UPLOAD_MAX_FILES_PER_UPLOAD` (20), `UPLOAD_MAX_ROWS_PER_SHEET` (500000), `UPLOAD_MAX_COLUMNS` (200), `UPLOAD_MAX_SHEETS` (50), `UPLOAD_MAX_UNCOMPRESSED_MB` (400), `UPLOAD_PENDING_TTL_HOURS` (24), `VALIDATION_MAX_ROWS` (150000 rows per data check, about 1.3 KB of memory each while it runs). The free instance has 512 MB of memory, so raise the size limits only with a bigger instance.

   AI column matching (optional): set `ANTHROPIC_API_KEY` (secret) on the API service to turn it on; `AI_MATCH_MODEL` defaults to `claude-opus-5-5`. Without the key, matching uses rules only and asks the person when unsure. `AUTO_EXCLUDE_MAX_SHARE` (0.02) is the largest share of error rows left out without asking. Processing (M5) has safe defaults: `PROCESS_TIME_LIMIT_SECONDS` (900), `REPORT_RUNS_WITH_FACTS` (3, report numbers kept for the latest processed uploads) and `REPORT_MAX_FACTS` (400000); none needs setting.

## 5. Vercel (web)

**Done on 2026-12-04:** project `profitpilot` in the ProfitPilot team, linked to this repo, root directory `frontend`, Next.js, Node 22. Production branch is `main`; the `staging` branch gets the stable URL in the table above.

**Done on 2026-12-04:** `BACKEND_URL` = `https://profitpilot-api-staging-ryo9.onrender.com` (environment **Preview**, branch **staging**). Without it the site proxies `/api/*` to localhost and sign-up shows "We couldn't reach ProfitPilot". `BACKEND_URL` is read at build time, so redeploy `staging` after changing it, then open `/status`: it should say *All systems running*.

**For uploads:** set `STORAGE_UPLOAD_ORIGIN` = the R2 S3 endpoint (`https://<account id>.r2.cloudflarestorage.com`) for the same environment and branch, then redeploy. The site's Content-Security-Policy only lets the browser connect to that origin besides itself; without it, uploads fail with a network error. It is not a secret.

## 6. Email (sign-up, password reset, invites)

The API refuses to start in production without `EMAIL_URL`, because sign-up and password reset depend on email.

1. Create an account with any transactional email provider that offers SMTP (Resend and Brevo both have free tiers).
2. Verify your sending domain there (it gives you DNS records to add). Until you own a domain, most providers only deliver to your own address, which is enough for testing.
3. Create SMTP credentials and build the connection string: `smtp+tls://<user>:<password>@<host>:587`. Put it in Render as `EMAIL_URL`; never commit it. Render's free web services block outbound SMTP on ports 25, 465 and 587 (the send times out), so on the free plan use the provider's alternate port, for Resend `smtp+tls://resend:<api key>@smtp.resend.com:2587`.
4. Keep `EMAIL_HOURLY_LIMIT` below the provider's free allowance (default 100 per hour). When the cap is hit, emails stop and an error is logged instead of using up the quota.
5. `EMAIL_DELIVERY=inline` sends during the request, which works without the paid worker. Switch to `celery` once the worker runs.

### Client IP for rate limits

Per-IP limits use the TCP peer by default (`TRUSTED_PROXY_HOPS=0`). Behind Render and Vercel that peer is a proxy, so all visitors share one IP for those limits; the per-account limits and lockouts still work. Before launch (M9), confirm how many proxies append to `X-Forwarded-For` on the live setup and set `TRUSTED_PROXY_HOPS` to exactly that number. A higher number lets callers forge their IP.

## Rotating a secret

Change it at the source (Neon, R2, or generate a new Django key), update the value in Render or Vercel, and redeploy. Rotating `DJANGO_SECRET_KEY` signs everyone out. Rotating `EMAIL_URL` credentials needs no other change.
