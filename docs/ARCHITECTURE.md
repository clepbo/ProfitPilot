# ProfitPilot: Stack and architecture

Status: **confirmed** by the project owner on 2026-12-04. Source: [PRD.md](PRD.md).
Items still marked **[Assumption]** are open and need confirming before the milestone that depends on them.
The short version for day-to-day work is [ARCHITECTURE_ESSENTIALS.md](ARCHITECTURE_ESSENTIALS.md).

---

## 1. Recommended stack

| Concern | Choice | Why |
|---|---|---|
| Backend API | **Python 3.13 + Django 5.2 LTS + Django Ninja** (typed REST API) | The core of the product is data wrangling (xlsx/csv, validation, aggregation), and Python's data tooling is the strongest. Django gives auth, migrations, permissions and an admin UI out of the box. |
| Data processing | **pandas + openpyxl** for reading, a small spec-driven validation engine (`core/validation/`), **DuckDB** for aggregations | Checks ("required field, type, range, relationship") are declared on the module's `FieldSpec`s and report row-level problems instead of dropping rows. Pandera was the first plan; a plain engine gave full control over plain-language, per-row messages without another dependency. DuckDB is fast on Parquet with no extra server. |
| Database | **PostgreSQL 16** with Row-Level Security | One database, tenant isolation enforced by the database itself (see §2). |
| Background jobs | **Celery + Redis** | Mature retries, timeouts, separate queues for heavy work (processing, PDF) and light work (file inspection). |
| File storage | **S3-compatible object storage** (Cloudflare R2 hosted, SeaweedFS locally) | Raw uploads, cleaned Parquet snapshots and exported PDFs. Private bucket, short-lived signed URLs only. |
| Frontend | **Next.js (React, TypeScript) + Tailwind + Apache ECharts** | ECharts covers KPI trends, comparisons and drill-down well. The same chart components are reused for the PDF (see §4). |
| PDF export | **ReportLab**, rendered on request (section 5) | No browser on the host and nothing kept in storage; draws its own simple charts. (Was: Playwright printing a report page.) |
| Excel export | **openpyxl** (already used to read uploads) | Summary, questions, a sheet per section with native charts. |
| Local dev / deploy | **Docker Compose** locally. Until launch: Next.js on **Vercel**, API and worker on **Render** (Docker), **Render Key Value** for Redis, **Neon** for Postgres, **Cloudflare R2** for files | Everything runs in Docker, so the host can change later. See [DEPLOYMENT.md](DEPLOYMENT.md). |

**Alternative considered and rejected:** an all-TypeScript stack (Next.js + Prisma + BullMQ). Fewer languages, but the validation and analytics code would be noticeably weaker than pandas/Pandera/DuckDB, and the data engine is the heart of this product.

The product is for businesses generally. Restaurants are the first module and the kickoff test data set, so nothing in `core/` may mention restaurants.

### Repo layout (monorepo)

```
backend/
  core/              # Layer A: accounts, workspaces, uploads, jobs, reports, exports, audit
  modules/
    base.py          # IndustryModule contract + registry
    restaurant/      # Layer B: Restaurant Intelligence module
  config/            # Django settings, URLs, Celery app
  bin/start.sh       # container start: gunicorn runs `manage.py startup` (migrate as owner, RLS role check, deploy checks) before opening the port
  gunicorn.conf.py   # preload + the startup hook
frontend/            # Next.js app (workspace UI + /print report pages)
docs/                # PRD, architecture, deployment
docker/              # local Postgres role setup, local S3 config
docker-compose.yml
render.yaml          # Render blueprint (API, worker, Key Value)
```

The platform layer lives in `backend/core/` rather than `backend/platform/`, because a top-level Python package named `platform` would shadow the standard library module of the same name.


---

## 2. Per-business data isolation

Model: **shared database, shared schema, `business_id` on every tenant-owned row**, defended in three layers.

1. **Application layer.** Every request resolves the active business from the URL (`/api/b/{business_id}/...`) and checks the user's `Membership(user, business, role)`. Tenant models use a `TenantScopedManager` that refuses to query without a business context.
2. **Database layer (Postgres RLS).** Every tenant table has a policy `business_id = current_setting('app.business_id')::uuid`. Middleware runs `SET LOCAL app.business_id = ...` at the start of each request transaction; Celery tasks do the same from the job's business. The app connects as a role **without** `BYPASSRLS`, so a missed filter in code returns nothing instead of another tenant's data. Platform-admin tooling uses a separate DB role.
3. **Storage layer.** Object keys are prefixed `businesses/{business_id}/...`. Files are never served directly; the API checks membership, then issues a signed URL valid for a few minutes.

Roles from the PRD map to `Membership.role`: Owner, Manager, Analyst, Viewer. Platform Administrator is a separate flag on the user, not a business role. A user can belong to several businesses and switch between them (business switcher, in the MVP).

Database roles: migrations run as the schema owner (`DATABASE_MIGRATE_URL`). The app connects as a separate role with `NOSUPERUSER NOBYPASSRLS` (`DATABASE_URL`). `manage.py check_db_role` runs before every deploy and fails it if the app role could bypass RLS.

**Guarantee test:** an automated test suite creates two businesses and asserts every API endpoint and every task returns 404/empty for the other business's IDs. This covers the acceptance criterion "Separate businesses cannot access one another's data".

Audit: an append-only `AuditEvent(business_id, actor_id, action, target, at)` for logins, uploads, mapping confirmations, report generation, exports and membership changes.

### How it is built (M2)

- **Code.** `core/workspaces/`: `tenancy.scope()` opens a transaction and sets the context variable read by `TenantManager` plus the transaction-local Postgres settings `app.business_id`, `app.user_id`, `app.user_email` (`set_config(..., true)`, safe with PgBouncer transaction pooling). The `@workspace(Perm.X)` decorator takes the business from `/api/b/{business_id}/...`, loads the caller's membership inside that scope (404 if none, 403 if the role lacks the permission) and runs the view there. Tenant models subclass `TenantModel`; `Model.objects` raises `TenantContextMissing` outside a scope, `Model.unscoped` is for deliberate cross-business reads (still filtered by RLS).
- **Policies** (`core/rls.py`, migration `0003`). Every tenant table: `ENABLE` + `FORCE ROW LEVEL SECURITY` and `tenant_isolation` (`business_id = app.business_id`, all commands). Extra read-only policies: a user's own memberships (`user_id = app.user_id`, for the switcher), open invitations addressed to the user's verified email, and businesses the user belongs to or is invited to. `core_auditevent` has SELECT and INSERT policies only, so the app role can never update or delete an event. Account-level events (sign-in, sign-out) have no business and are visible only to their actor.
- **New tenant tables** subclass `TenantModel` and add `RunSQL(enable_tenant_rls(table), disable_tenant_rls(table))`. `core/tests/test_rls.py` fails for a tenant table without forced RLS and a policy; `core/tests/test_isolation.py` reads the API schema and calls every `/b/{business_id}` endpoint as an outsider, and fails for any new non-workspace endpoint until it is reviewed and listed.
- **Tests run under RLS.** CI connects as a superuser, which skips RLS, so `conftest.py` switches every database test to a restricted role (`SET ROLE pp_test_app`, `NOSUPERUSER NOBYPASSRLS`).
- **Permissions** (`core/workspaces/permissions.py`). Owner: everything. Manager: view, generate and export reports. Analyst: view, manage datasets (upload, map, confirm), generate and export reports. Viewer: view dashboards and reports. Only Owners manage members, business settings and see the activity log. A business always keeps at least one Owner (owner rows are locked while roles change).
- **Invitations.** 7-day, single-use links; only a SHA-256 of the token is stored. The link's `#fragment` carries the token and the invited address (fragments never reach a server). A newcomer opens it, sees who invited them (`POST /api/invitations/preview`, needs token + address), types their name and a password, and is in (`POST /api/invitations/join`): the account is created with that address already confirmed, since the link is the proof, they join and are signed in. An address that already has an account must sign in and accept instead, so a link can never set someone's password. A signed-in person whose address is still unconfirmed can accept with a valid token for that address, which confirms it. Anyone else gets a 400, so a forwarded link is useless to others. The inviter gets the link once in the API response, plus `email_sent: false` when the provider refused the email, so they can share it themselves; invitees also see open invitations in the app after signing in. Rate limits: 30 invitations per business and 50 per user per hour, 10 new businesses per user per hour; preview and join share the verify and register per-IP limits.
- **Storage** (`core/storage.py`). Keys are built only through `business_key(business_id, ...)` from safe path segments; `signed_download_url` refuses any key outside the business's prefix and signs for 5 minutes.
- **Known limit.** Deleting a user or a business needs a privileged path (rows of other tenants are invisible to the app role); account deletion processing (M9) must run as a separate role.

---

### Accounts and sign-in (M1)

Code: `backend/core/accounts/`, model `core.User` (email is the login; UUID ids).

- **Sessions, not tokens.** Django's server-side sessions in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` and `__Host-` prefixed in production), one week long, and API responses are marked `Cache-Control: no-store`. Logout deletes the session row, so a copied cookie stops working. A password change or reset signs out every other session.
- **CSRF.** The browser gets a token from `GET /api/auth/csrf` and sends it as `X-CSRFToken` on every POST, including anonymous ones (login, register, reset). The Origin must be in `DJANGO_CSRF_TRUSTED_ORIGINS`.
- **Email verification.** New accounts can sign in but must verify before using a workspace (`verified_user` auth class in `core/accounts/security.py`; every workspace endpoint uses it).
- **Email links** (verification, reset, email change) are single-use, expire (24 h, 30 min, 1 h), are stored only as SHA-256 hashes, travel in the URL fragment (`#token=`, never sent to a server or logged), and are replaced when a newer one is sent. A password change or reset cancels pending email changes. Verification needs a button click, so link scanners can't use them up.
- **No account enumeration.** Register and reset answer the same for known and unknown emails; failed sign-ins share one message; lockouts apply to unknown emails too.
- **Passwords.** Argon2 hashing; at least 8 characters; common, numeric, too-similar and breached passwords (Have I Been Pwned range API, k-anonymity, fails open if the service is down) are refused.
- **Rate limits** in Redis: per IP and per account for login, sign-up, reset and resend. Five wrong passwords lock that email for 15 minutes and email the owner. A global hourly cap (`EMAIL_HOURLY_LIMIT`) protects the email provider's quota.
- **Account settings.** Change password, change email (confirmed from the new address; the old one is told), and request deletion. All need the current password. Deletion requests are recorded on the user and processed by platform staff (M8).
- **Security log.** Logger `profitpilot.security` records sign-ins, failures, lockouts and account changes with user id and IP, never passwords, tokens or emails. Business-scoped `AuditEvent` rows (append-only, see section 2) record membership changes and sign-ins.

## 3. How industry modules plug in

The platform (Layer A) knows nothing about restaurants. A module (Layer B) is a Python package that registers one object implementing a fixed contract:

```python
class IndustryModule(Protocol):
    key: str                      # "restaurant"
    version: str                  # bumps when calculations change
    def dataset_schema() -> DatasetSchema
        # tables (orders, order_items, products, customers, outlets,
        # expenses, purchases, inventory, stock_movements, recipes),
        # fields, types, required/optional, relationships, column synonyms
    def validators() -> list[Check]       # module-specific rules beyond the schema
    def process(dataset: CleanDataset, ctx) -> MetricResults
        # pure function: validated tables in, metric tables out
    def dashboard_spec() -> DashboardSpec # KPI cards, charts, filters, bound to metric ids
    def metric_definitions() -> dict      # plain-language definitions, used in PDF appendix
    def insight_rules() -> list[Rule]     # later: written observations from computed numbers
```

How the platform uses it:

- **Registry:** modules are discovered at startup (Django app + a registry entry). A `ModuleActivation(business, module_key)` row controls which modules a business can use; the platform admin toggles it.
- **Mapping UI is generic:** it renders whatever `dataset_schema()` says, and pre-fills mappings from the synonyms list (`Order_Date` ↔ `Transaction_Date`). Saved mappings are reused for the next period's upload.
- **Validation is generic, driven by the module's schema:** types, required fields, minimums, uniqueness, category spellings and relationships (e.g. order items must reference an existing order) are declared on `TableSpec`/`FieldSpec`; module-specific rules beyond these can be added later as `validators()`.
- **Dashboards are spec-driven:** the frontend renders `dashboard_spec()` JSON, so a new module needs no new frontend pages for standard charts (custom components are still possible).
- **Storage of results:** each module owns its result tables (e.g. `restaurant_sales_daily(business_id, report_run_id, date, outlet_id, product_id, category, revenue, orders, ...)`) with the same RLS policy. Filters (date, outlet, product, category) query these pre-aggregated tables, so filtering is fast and doesn't reprocess.
- **Profit guard:** profitability metrics declare their required inputs (e.g. product cost coverage ≥ a threshold). If inputs are missing or unreliable, the metric is returned as *unavailable, with the reason*, never substituted with revenue. Threshold: **95% of revenue must have cost data** (confirmed 2026-12-04).

Adding the HR or Retail module later = a new package implementing the contract, plus its result tables. No changes to auth, upload, jobs, exports or admin.

### Business profile and industries (onboarding)

ProfitPilot is for businesses in general. When a business is created, the owner picks **what kind of business it is** and answers a few plain questions about how it runs. Those answers decide how its data is read.

- **Industries come from modules.** Each module lists the industries it serves (`Industry(key, label, description, module_key, terms, options)`). Restaurant, café and bar businesses use `restaurant`. Every other industry (shop, wholesale, services, hotel, making goods, something else) uses the generic **`general`** module, which reads sales, products or services, expenses and optional locations. `modules.base.module_for_industry()` falls back to `general` for blank or unknown industries, so any business can upload.
- **Stored on the business:** `Business.industry` (industry key, blank until set), `Business.profile` (answers keyed by question key) and `Business.onboarded_at`. Answers are checked against the industry's questions on save (`core.profiles.clean_answers`). Always read them through `core.profiles.profile_answers()`, which fills in defaults and ignores stale values.
- **Questions:** the platform asks every business three (`locations`: one/few/many, `channels`: in_person/delivery/online/b2b, `cost_types`: stock/staff/rent/utilities/delivery/marketing). An industry can reword their options, and a module can add its own via the optional `profile_questions()` hook (`ProfileQuestion`, `ask_at="onboarding"|"later"`). "Later" questions keep their defaults until the data shows they matter, which keeps onboarding to a few taps.
- **What the answers change:** new uploads use the industry's module (`DataUpload.module_key`; earlier uploads keep theirs). The module is seen through the profile (`core.profiles.profiled()` -> `modules.base.ProfiledModule`). For example, a single-location business doesn't need a location column (fields referencing a `TableSpec(locations=True)` table stop being required). AI column matching is told the industry and answers. The interface uses the industry's words (`terms`: "menu items", "shops"). The analytics engine reads the same answers (for example, no per-location reports with one location, and which costs to expect for the profit guard).
- **API:** `GET /api/onboarding` (industries with their words and questions), `GET/PUT /api/b/{id}/profile` (Owner to change). Changes are audited (`business.profile_updated`). Businesses created before onboarding were set to `restaurant` by migration 0010 and are asked to confirm.

---

## 4. Background processing of uploads

Each upload goes through explicit, visible stages. Every stage is a Celery task that updates a `Job` row (`stage`, `status`, `progress`, `error`, timestamps), which the UI polls (or streams via SSE).

```
UPLOADED → INSPECTED → MAPPED → VALIDATED → CONFIRMED → PROCESSED → READY
                                                        ↘ FAILED (with reason)
```

1. **Upload.** Browser uploads directly to object storage with a pre-signed URL (keeps large files off the API server). A `SourceFile` row records name, size, checksum. Files can be removed or replaced until processing starts. 50 MB per file by default (`UPLOAD_MAX_FILE_MB`).
2. **Inspect** (light queue). Read sheet names, headers, row counts and a 50-row preview. Guess which sheet is which table using the module's synonyms.
3. **Map** (user). Guided mapping screen; user confirms sheet→table and column→field.
4. **Validate** (heavy queue). Apply mapping, run Pandera + module checks. Every problem becomes a `ValidationIssue(row_ref, field, severity, code, message, suggestion)`. Rows are tagged valid / warning / error; **nothing is deleted or modified in the source**. Produces the data-quality summary (received, valid, warnings, needing correction, unmatched fields, recommended fixes).
5. **Confirm** (user). User accepts warnings or uploads corrected files.
6. **Process** (heavy queue). The confirmed files are cleaned again with the validation engine and recorded as an immutable `DatasetVersion` (file checksums, mapping, decisions, row counts). The module's `process()` turns the clean rows into daily facts. A `ReportRun` records dataset version, module version, parameters and coverage, which gives traceability for "how was this number calculated". See "How it is built (M5)".
7. **Ready.** Dashboard available; the `ReportRun` appears in report history.

Reliability: tasks are idempotent (keyed by job id), have time limits and limited retries, and any exception sets `FAILED` with a user-readable message plus a stack trace visible only to platform admins. The admin interface lists jobs across businesses for monitoring.

### How it is built (M3: upload, inspection, preview)

Code: `backend/core/uploads/` (industry-neutral), models `DataUpload`, `SourceFile`, `Job`, `StorageUsage` in `core/models.py`, UI in `frontend/src/components/uploads/` (`/b/{id}/data`).

- **Who.** Every upload endpoint needs `Perm.MANAGE_DATASETS` (Owner, Analyst). Raw files can hold customer details, so Managers and Viewers never see them.
- **Direct-to-storage upload.** `POST .../uploads/{uid}/files` checks the name (`.xlsx` or `.csv` only), the declared size (`UPLOAD_MAX_FILE_MB`), the file count and the quota, then returns a PUT URL signed for 5 minutes for one generated key `businesses/{bid}/uploads/{uid}/{file id}.{ext}`, with `Content-Length` and `Content-Type` in the signature. The user's file name is only ever displayed (cleaned of folders and control characters). `.../complete` checks the stored size with a HEAD request, then queues inspection. R2 supports only presigned PUT (no POST policies), and the bucket needs a CORS rule for the site's origin; the site's CSP allows `STORAGE_UPLOAD_ORIGIN`.
- **Safety checks** (`core/uploads/safety.py`, on the stored bytes): content must match the extension; old `.xls`, encrypted workbooks, macros (`vbaProject.bin`, macro-enabled content types), zip bombs (compression ratio, total and shared-strings size caps) and binary "CSV" files are refused; XML goes through defusedxml (openpyxl uses it automatically), so entity tricks are refused; sheet, row and column caps are enforced while streaming. A refused file is deleted from storage at once and keeps a plain-language reason. `neutralize_formula()` is the guard every spreadsheet or CSV export must use (M7).
- **Inspection** (`inspect.py`, `tasks.py`): streamed reading (openpyxl read-only with `reset_dimensions()`, `csv` with encoding and delimiter detection). For each sheet: header row, columns with a rough type and blank count, row count, empty rows and up to 50 preview rows (a per-file cell budget keeps the result small). Nothing is changed or dropped silently; anything skipped (rows above the header, empty rows) is listed as a note.
- **Table detection** (`detect.py`): the module's `dataset_tables()` (`modules.base.TableSpec`, `FieldSpec` with synonyms) are matched by normalised sheet and column names; required fields count double. The guess, matched columns, missing required fields and unrecognised columns are shown; the user confirms in mapping (M4).
- **Jobs.** `Job` rows hold status, progress, the current step and a user-readable error. `JOB_RUNNER=celery` queues to the worker; `JOB_RUNNER=thread` (staging on Render's free plan, no worker) runs the task in a background thread of the API process. Unexpected errors end in `FAILED` with a generic message and a logged traceback; "Try again" re-queues failed or stuck jobs.
- **Stages.** An upload is `uploaded` while files arrive or are inspected and `inspected` once every remaining file is read. Files can be added, replaced or removed only in those two stages.
- **Quota.** Per business: sum of its files (under RLS). Whole bucket: one `StorageUsage` row updated with a conditional `UPDATE ... WHERE bytes_used + n <= limit`, so concurrent uploads can't overshoot. Operators are emailed at `STORAGE_ALERT_PERCENT`. Files whose upload never completed are deleted after `UPLOAD_PENDING_TTL_HOURS`, checked whenever the business starts a file or lists uploads (no scheduler needed).
- **Audit.** `upload.created`, `upload.file_added`, `upload.file_replaced`, `upload.file_removed`, `upload.file_rejected`, `upload.file_inspected`, `upload.discarded`, with the file name, size and kind (never contents).

### How it is built (M4: mapping, validation, data quality, confirm)

Code: `backend/core/validation/` (industry-neutral), models `SavedMapping`, `ValidationRun`, `ValidationIssue` (+ `DataUpload.mapping`), UI in `frontend/src/components/uploads/` (`MappingPage`, `QualityReport`).

- **Schema (#28).** `modules.base.FieldSpec` carries `type` (id, text, category, number, date, datetime), `required`, `min_value`/`positive`, `references` ("orders.order_id") with a severity, `blank_warning`/`blank_note`, and category `equivalents`. `TableSpec` carries `required` and `unique` (the fields that identify a row). The restaurant schema lives in `modules/restaurant/module.py`.
- **Mapping (#29, #30).** `GET .../mapping` suggests, per sheet, the mapping already on this upload, else a `SavedMapping` for the same set of column names (signature = module + sorted normalised headers, so file and sheet names don't matter), else the inspection guess. `POST .../mapping` checks every name exists (422 otherwise), refuses while a required table or field is unmapped or a field is on two columns, saves the mapping, remembers each sheet layout, and queues validation. Stage → `mapped`.
- **Validation (#31, #32).** A job (`validate_upload`) streams each mapped sheet from storage (`reader.py`, same header and blank-row rules as inspection; rows numbered as in Excel) and runs `engine.py`. Each problem is a `ValidationIssue(table, sheet, row, column, field, severity, code, message, suggestion, value)`. Checks and severities are listed at the top of `engine.py`; the messy sample workbook's README is the oracle (`core/tests/test_validation_engine.py`). Text dates are read year-month-day or day/month/year (month/day only when a column can only be read that way; ambiguous columns get a warning). Amounts typed as text ("₦350,000") are read with a warning. Exact duplicate rows are warnings and count once; a reused ID with different values is an error. Up to 200 issues are stored per table/field/check; the counts are always complete. Stage → `validated`.
- **Data-quality summary (#33).** `ValidationRun.summary`: totals and per-table counts (received, valid, with warnings, needing correction), unmatched columns, unmapped fields, optional tables not uploaded, notes (e.g. walk-in orders without a customer), relationships that couldn't be checked, and issue groups with a recommended action and sample rows.
- **Confirm (#34).** Files stay replaceable while `mapped`/`validated`; any file change drops the results and sends the upload back to inspection (the mapping is kept as the suggestion). `POST .../confirm` accepts warnings. Rows needing correction block it unless the person sets `exclude_error_rows` (decided by the owner 2026-12-07): recorded on the run and in the audit log, and must be shown with reports. Stage → `confirmed`; files are locked.
- **What the person sees (simplified 2026-12-07 at the owner's request: busy owners, no jargon).** When every used sheet is confidently matched (`recognised` from `GET .../mapping`; each entry has a `level`: saved, current, or a strong detection/sheet-name match is `high`), the upload page shows one line and a "Looks right, check my data" button, skipping the mapping screen. Choosing files on Data uploads creates the upload and sends them (files are handed over in memory, `uploads/handoff.ts`); the upload page shows a card per file, "Add more files", a three-step tracker (add files, check data, see reports) and the next step as one button. Matching then runs on its own (2026-12-08): when nothing essential is missing the matches are confirmed and the data check starts without a click (`MatchPanel`); otherwise the person answers plain questions one at a time, picking from example values of their own file (`mapping.ts` `questions`). The Overview leads with a drop zone until the first upload is confirmed. The full mapping screen is optional: one compact list of sheets; it asks only "Which column has the X?" for missing or doubled required fields, with every column behind "See N matched columns". The data check (`QualityReport` + `quality.ts`) shows one verdict, at most five plain cards (one per table with errors, category spellings, warnings that affect results), a "Handled for you" line (repeated rows, ₦ amounts, ignored columns) and one Continue button that states how many rows will be left out. Everything else is under "See full details". Each card links to `GET .../validation/issues.csv` (same filters as the issues list; every cell passes `neutralize_formula`).
- **AI matching (2026-12-08, owner's choice "fully automatic, with AI").** `core/validation/ai_match.py`. Runs inside `GET .../mapping` only when the rules leave a problem or an unsure sheet, the stage is mappable and `ANTHROPIC_API_KEY` is set (never in tests). It sends the module's table and field keys plus, per sheet, the sheet name and column names with up to 3 sample values of at most 40 characters (no file names, no full rows). The answer is constrained by a JSON schema of enums, re-checked on the server (real sheet indices, real columns, real fields, no column used twice) and cached for an hour per upload and sheet layout. Unsure entries take the AI's match; confident ones only get missing required fields filled. Failures fall back to rules and questions. Cell values are treated as data in the prompt and can only steer the output to valid keys.
- **Automatic leave-out.** After validation, if rows needing correction are at most `AUTO_EXCLUDE_MAX_SHARE` (2%) of the rows received, the task confirms on its own: error rows left out, every category group merged, `ValidationRun.decisions["auto"] = true`, audit `upload.confirmed` with `automatic: true` and the person who confirmed the mapping as actor. Above that share the person is asked as before. The confirmed page says "Your data is ready" with how many rows were left out and a CSV of them.
- **What leaving rows out costs (2026-12-08, owner asked).** `TableSpec.measure` (restaurant: order total) and `slices` (outlet, month) let the engine report `summary.impact`: the value of the rows needing correction, its share of sales, and the worst slice. Automatic leave-out now needs all three under the limits: rows and value at most `AUTO_EXCLUDE_MAX_SHARE` (2%), and no slice of at least 1% of sales losing more than `AUTO_EXCLUDE_MAX_SLICE_SHARE` (5%). The data check and confirmed page state the value ("worth ₦1.2M, 0.3% of your sales") and call out the slice. Reports (M5-M7) must carry the same coverage line and mark figures with missing data.
- **Rows to fix.** The task stores every row needing correction (first 5,000) with its values and problems in `ValidationRun.fix_rows` (deferred on reads). `GET .../validation/rows-to-fix.xlsx` builds a workbook: a "Read me" tab, one tab per table with the field labels as headers, red problem cells with a note, "What to fix", and a hidden `ProfitPilot ref` column (`file id|sheet|row`). Cards show the first rows in place ("See which rows") and the matching screen flags each sheet ("N rows to fix") and, before a check, column hints (empty, gaps in required fields, values that don't look like numbers or dates).
- **Corrections go back in.** Dropping the corrected workbook into the same upload is recognised by the ref column (`mapping.suggest` source `fixes`, matched by tab and header labels, never saved as a layout). The engine drops each original row a corrected row points at (`summary.corrected`), so the corrected rows take their place. Uploads stay open to file changes while `confirmed` until processing starts (M5); any change drops the results and checks again.
- **Category decisions.** The summary lists `category_groups` (spellings the module's `equivalents` treat as one category, e.g. "drinks"/"Beverages" → "Drinks"). `POST .../confirm` takes `merge_categories` (group ids; unknown ids → 422) and stores them in `ValidationRun.decisions["merge_categories"]` and the audit record. Default in the UI: merge.
- **Who and audit.** All endpoints need `Perm.MANAGE_DATASETS`. Mapping confirmations and re-checks are rate-limited (validation reads whole files). Audit: `upload.mapping_confirmed`, `upload.validated` (counts), `upload.confirmed` (counts, exclusion).
- **For M5.** Processing works from the confirmed run's mapping and the same engine, so the rows excluded and the parsed values (e.g. "₦350,000" → 350000) match what the person saw. Count exact duplicates once. Apply `ValidationRun.decisions` (merge the chosen category spellings) before calculating, and show reports' readers how many rows were left out and whether that was automatic (`decisions.auto`).

### How it is built (M5: processing and the profit engine)

Code: `backend/core/processing/` (industry-neutral), `backend/modules/processing.py` (the contract), `backend/modules/commerce.py` (shared sales/profit maths for any business that sells things), `backend/modules/restaurant/` and `backend/modules/general/`; models `DatasetVersion`, `ReportRun`, `ReportFact`; UI in `frontend/src/components/reports/` (`/b/{id}/reports`, Overview summary, processing card on the upload page).

- **Start.** Confirming an upload (by hand or automatically) starts processing: stage `processed`, one `process_upload` job. Files are locked only while `processed`; a `ready` or `failed` upload can take file changes again, which drop the results and check again.
- **Same rows as the data check.** The task re-reads the confirmed files (`validation.tasks.sheet_inputs`) and runs `engine.clean()`: the same parsers, duplicate rule and corrected-row replacement, so "kept" and "left out" are exactly what the person saw. If the totals differ from the confirmed `ValidationRun`, the job fails with "your files changed". `ValidationRun.decisions` are applied (category merges) before calculating.
- **Profile drives interpretation.** The module gets a `ProcessContext` (currency, time zone, industry, profile answers via `core.profiles.profile_answers`, industry words). Examples: restaurant `cost_source` (dish costs from recipes or the product sheet), `sales_include_tax` + `tax_rate` (sales shown before tax), `week_starts`. All of these default to safe values and are asked later, never at onboarding. Data wins over answers where they disagree (e.g. several outlets in the data still get the outlet comparison).
- **Facts, not finished reports.** `process()` writes daily pre-aggregates as `ReportFact(kind, day, data)` rows (sales by outlet/channel/payment/status, items, customers, expenses, stock moves). Core adds `_used`/`_left_out` facts per day from the table's `measure`, so every period has its own coverage. `REPORT_MAX_FACTS` caps a run; facts are kept for the latest `REPORT_RUNS_WITH_FACTS` runs (older runs stay listed, without numbers).
- **Reports at read time.** `GET /b/{id}/reports/latest` (and `/reports/{run_id}`), `Perm.VIEW_REPORTS`, with `period` (day, week, month, quarter, year, custom, all), `anchor`/`start`/`end`, `outlet` and `compare`. `core/processing/periods.py` resolves the period and the one before (only when the data reaches back that far); the module's `report()` returns sections, each with a plain verdict, metrics with change and direction, a trend series, detail tables, notes and definitions. Every response has a coverage line ("Based on 98.5% of your orders by value. 3 rows worth ₦350k were left out…"), which includes rows with unreadable dates and whether leaving out was automatic.
- **Profit guard.** Gross profit only when items with a known cost make at least 95% of item sales; gross profit = costed sales − their cost (never overstated by uncosted items) and the margin is over costed sales; otherwise "Profit isn't shown yet" with the reason and coverage. Profit after running costs = gross profit − expenses, leaving out stock purchases so stock isn't counted twice.
- **Reliability.** Soft time limit `PROCESS_TIME_LIMIT_SECONDS`; storage errors retry twice (Celery only); any other failure sets the job and upload `failed` with a plain message, the trace in `Job.detail` for admins, and a "Try again" (`POST .../processing`, rate-limited). Audit: `report.processing_started`, `report.generated`, `report.failed`.
- **Immutability.** `DatasetVersion` refuses `UPDATE` with a database trigger; all three tables are tenant tables with RLS.
- **Decision (2026-12-10).** Reports use the latest processed upload's run; uploads are not combined yet (open question 3). Source files stay in storage and are reproducible from the recorded checksums, so no Parquet snapshot is written for the MVP.

### How it is built (M6: interactive dashboards)

Code: `backend/modules/dashboards.py` (layout contract), `commerce.dashboard_pages` (pages every selling business gets), each module's optional `dashboards(ctx)`; UI in `frontend/src/components/dashboards/` (`/b/{id}/dashboards`).

- **No second set of numbers.** A dashboard page is a layout of widgets that point at figures the report already holds (`"<section>.<metric|series|table>"`). The report response carries `dashboards`: the pages for this business, with widgets the data can't fill already dropped. A page with nothing to draw shows its section's "missing" message instead.
- **Pages by business type.** The module picks the pages and words: every seller gets Sales overview, Performance, Customers (Clients for services, Guests for hospitality, Buyers for wholesale), what they sell (Menu for restaurants, Services, Products), and Profit and costs; restaurants also get Stock. Profile answers shape them (one location: Performance leads with the week rather than an outlet comparison). A module without a layout gets one page per section.
- **Interaction.** Period and outlet filters scope every chart and refetch the report; clicking a month or week on a trend zooms into it; clicking an outlet shows only that outlet; clicking a category slice narrows that page's rankings and tables in the browser (`highlight`, `full`); "Back to …" undoes the last step. Every chart has a hover/keyboard readout and a table view. Trends cover only the days the data reaches, so a year with data from June doesn't open with empty months.
- **Charts.** Plain SVG, no chart library. Single series in the brand green; splits use six categorical colours in fixed order (`--series-1..6` in `globals.css`, light and dark sets validated for colour-blind separation), coloured by name, never by rank; more than five slices fold into "Other".
### How it is built (in-app data editor)

Code: `backend/core/validation/edits.py` and `editor_api.py`, model `RowEdit`; UI `frontend/src/components/uploads/DataEditor.tsx` at `/b/{id}/data/{upload}/edit` (owner's request 2026-12-12: fix rows the data check can't use inside the app, adjust any row, download the corrected data).

- **Edits are a layer, never a file change.** A `RowEdit(upload, file, sheet, row, values, removed)` holds the text typed for some mapped fields of one row, or marks the row removed. `validation.tasks.sheet_inputs` passes each sheet's edits to the engine (`SheetInput.edits`/`removed`), which applies them while reading. So the data check, processing and the download read the same edited rows; `summary.edited`/`summary.removed` count them. The uploaded file is untouched and its checksum still matches. Edits survive a file being added; they go with their file when it is removed or replaced.
- **Checked as typed.** Number and date fields must parse (422 with the row and field otherwise). Dates are stored as year-month-day so an edit can't change how the rest of a sheet's dates are read. Blank is allowed (the data check decides whether the field may be empty). Up to 1,000 rows per save, 20,000 edited rows per upload, 500 characters per cell.
- **Save → check → reports.** Saving (`POST .../editor/changes`) or `undo-all` needs the upload mapped and not `processed` (locked while processing), refuses while a data check runs, sends the upload back to `mapped` and starts the data check. If the person had confirmed the previous check, their choice carries over (`ValidationRun.decisions["carry"]`): when no more rows need fixing than before, the run is confirmed with the same leave-out and category merges and processing follows without a click. Otherwise the upload waits on the data check screen as usual.
- **Views.** `GET .../editor/rows?view=fix` lists rows needing correction from `ValidationRun.fix_rows` (already edited values, problems per cell; no file read). `view=all|changed` streams one mapped sheet from storage (50 rows a page, optional search, rate-limited) with edits applied and problem rows marked.
- **Download.** `GET .../editor/download.xlsx`: every mapped sheet with all its original columns, edits applied and shaded, removed rows left out, rows corrected through a rows-to-fix file put back in place; every text cell passes `neutralize_formula`.
- **Who and audit.** `Perm.MANAGE_DATASETS`; tenant table with RLS; fingerprint of the `DatasetVersion` includes a digest of the edits. Audit `upload.rows_edited` (counts and the first 50 changes with the values typed) and `upload.edits_undone`.

Saved datasets: each processed upload creates a new `DatasetVersion`. **[Open]** Combining several uploads (e.g. one file per month) into one history needs merge rules; until then the latest upload's run is the report.

---

## 5. Report exports (PDF and Excel) and owner questions

**How it is built (M7, 2026-12-12).** Code: `backend/core/exports/` (industry-neutral), `backend/modules/faq.py`; UI in `frontend/src/components/reports/ReportsPage.tsx`.

- **Same payload as the page.** `GET /b/{id}/reports/latest/export` and `/reports/{run_id}/export` take the report query (`period`, `anchor`/`start`/`end`, `outlet`) plus `format=pdf|xlsx`, build the report with `core.processing.reports.build` and draw it. No figure is recomputed, so an export always matches the screen. `Perm.VIEW_REPORTS`, its own rate limit (`exports-user`, 60 an hour), audit `report.exported` (format, period), `Cache-Control: no-store`. The page links to the run and resolved period on screen.
- **PDF** (`core/exports/pdf.py`, ReportLab): cover band (business, period, compared period, generation time), coverage line and notes, key-figure tiles with coloured changes, "In one line" (every section verdict), then per section a coloured band, verdict box (tone colour), figure tiles, trend bar chart, share bar chart (fixed categorical colours, value and share labels), up to three tables (10 rows, zebra, coloured changes), then "Questions you might ask", "More you can see", metric definitions and the data source line. Fonts: DejaVu Sans (`fonts-dejavu-core` in the image) for currency signs such as ₦; falls back to ReportLab's Vera with the currency code. Text from the data is escaped before ReportLab's markup parser.
- **Excel** (`core/exports/xlsx.py`, openpyxl): Summary (key figures, coloured verdicts), Questions, one sheet per section (figures with previous period and change, every table in full, the trend as rows, native bar charts, coloured tab), How it's worked out. Numbers stay numbers with formats. Every text cell goes through `neutralize_formula()`.
- **Owner questions (FAQ).** Each report payload has `faq: [{key, question, answer, topic}]`, shown at the end of the page and of both exports. A module may implement `faq(sections, query, ctx)` (optional in the contract); `modules/faq.py` gives `Ask` helpers and `COMMERCE_ASKERS` (sales total, profit, best and slow sellers, top category, busiest weekday, peak day, average order, channels and payments, cancellations, returning and best customers, best outlet, spending, missing costs), and restaurant adds stock questions (waste, running low, top supplier). Answers only restate numbers already in the sections, in the business's words ("menu item", "outlet"); when data can't answer (e.g. profit under the 95% guard) the answer says what's needed. No AI writes numbers.
- **Decision (2026-12-12): rendered on request, not stored.** One report renders in well under a second, so the file is streamed back directly instead of a queued job writing to storage. That keeps R2 inside its free tier and needs no Chromium on the host, which is why ReportLab replaced the earlier Playwright plan (the PDF draws its own simple charts rather than reusing the web charts). Export history with signed links (issue #55) is therefore not built; if it is wanted, store the rendered bytes under `businesses/{id}/exports/` and list them.

---

## 6. Platform administration

MVP: a separate admin area at `/admin` (Django admin, staff-only, separate DB role) for businesses, users, module activation, job monitoring and error review. A custom admin UI can replace it later. Subscription plans are modelled (`Plan`, `Subscription`) but billing is out of MVP scope per the PRD.

---

## 7. Decisions and open questions

Decided 2026-12-04: Python/Django + Next.js stack; hosting until launch as in section 1; profit guard at 95% cost coverage; business switcher in the MVP; synthetic restaurant workbooks (no real customer data) as test fixtures in `backend/modules/restaurant/tests/fixtures/`.

Still open:

1. Data region for production (affects the Neon and R2 region choice at launch).
2. Maximum expected file size and row counts per upload (50 MB per file is assumed for the MVP).
3. Merge rules when a new upload overlaps an earlier period. Until agreed, reports show the latest processed upload only (M5).
