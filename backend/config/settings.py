"""
ProfitPilot settings.

One settings module for every environment. Behaviour is driven entirely by
environment variables (see ../.env.example), so secrets never live in code:
locally they come from a git-ignored .env file, in staging and production
from the host's secret store (Render / Vercel environment settings).

DJANGO_ENV selects the environment: "development", "test" or "production".
Production refuses to start without the secrets it needs.
"""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
# A local .env file is a convenience for development only. Hosts inject real
# environment variables, which always take precedence over the file.
env.read_env(BASE_DIR.parent / ".env", overwrite=False)

DJANGO_ENV = env.str("DJANGO_ENV", default="development")
if DJANGO_ENV not in {"development", "test", "production"}:
    raise ImproperlyConfigured(f"Unknown DJANGO_ENV {DJANGO_ENV!r}")
IS_PRODUCTION = DJANGO_ENV == "production"

# --- Core -------------------------------------------------------------------

DEBUG = env.bool("DJANGO_DEBUG", default=False) and not IS_PRODUCTION

if IS_PRODUCTION:
    SECRET_KEY = env.str("DJANGO_SECRET_KEY")  # required: raises if missing
    if len(SECRET_KEY) < 50:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be at least 50 characters")
else:
    SECRET_KEY = env.str(
        "DJANGO_SECRET_KEY",
        default="dev-only-insecure-key-never-use-in-production-0123456789abcdef",
    )

ALLOWED_HOSTS: list[str] = env.list(
    "DJANGO_ALLOWED_HOSTS",
    default=[] if IS_PRODUCTION else ["localhost", "127.0.0.1", "0.0.0.0", "api"],  # noqa: S104
)
# Render injects the service's public hostname; trust it automatically.
if render_host := env.str("RENDER_EXTERNAL_HOSTNAME", default=""):
    ALLOWED_HOSTS.append(render_host)
if IS_PRODUCTION and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is required in production")

# The browser talks to the Next.js site, which proxies /api/* here, so the
# request's Origin is the site's URL, not this API's host. List every site
# URL that may call the API (production, the staging branch URL).
CSRF_TRUSTED_ORIGINS: list[str] = env.list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    default=[] if IS_PRODUCTION else ["http://localhost:3000", "http://127.0.0.1:3000"],
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Layer A: shared platform
    "core",
    # Layer B: industry modules
    "modules.restaurant",
    "modules.general",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.no_store_api_responses",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Database ---------------------------------------------------------------
# DATABASE_URL is the *application* role. It must not be a superuser and must
# not have BYPASSRLS, otherwise row-level security (tenant isolation) is
# silently skipped. `manage.py check_db_role` enforces this on deploy.
# Migrations run separately as the owner role (DATABASE_MIGRATE_URL, see
# bin/predeploy.sh).

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://profitpilot_app:profitpilot_app@localhost:5432/profitpilot",
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DATABASE_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
# Neon's pooled endpoint is PgBouncer in transaction mode, which cannot hold
# server-side cursors across transactions.
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
# Not ATOMIC_REQUESTS: liveness probes must not open a database connection
# (Neon would wake its compute on every probe). Tenant-scoped endpoints (M2)
# open their own transaction and `SET LOCAL app.business_id` inside it.
if IS_PRODUCTION:
    DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = "require"

# The schema-owner role, used only by `manage.py startup` to apply migrations
# before the web server starts (bin/start.sh). Request handling always uses
# "default". Not defined in tests, which migrate the test database directly.
if env.str("DATABASE_MIGRATE_URL", default="") and DJANGO_ENV != "test":
    DATABASES["migrate"] = env.db("DATABASE_MIGRATE_URL")
    DATABASES["migrate"]["CONN_MAX_AGE"] = 0
    if IS_PRODUCTION:
        DATABASES["migrate"].setdefault("OPTIONS", {})["sslmode"] = "require"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Auth -------------------------------------------------------------------
# Accounts live in the platform layer (core). Email is the login name.

AUTH_USER_MODEL = "core.User"

PASSWORD_HASHERS = [
    # Argon2id with OWASP's recommended cost (see core/accounts/hashers.py).
    "core.accounts.hashers.TunedArgon2PasswordHasher",
    # Kept so hashes made by older hashers still verify; they are upgraded
    # to Argon2 on the user's next successful login.
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
if DJANGO_ENV == "test":
    # Fast hashing keeps the test suite quick; never used outside tests.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    # Rejects passwords found in known data breaches (Have I Been Pwned,
    # k-anonymity: only the first 5 characters of the SHA-1 hash leave the
    # server). Disabled in tests, which must not call the internet.
    {"NAME": "core.accounts.passwords.BreachedPasswordValidator"},
]
PWNED_PASSWORDS_ENABLED = env.bool("PWNED_PASSWORDS_ENABLED", default=DJANGO_ENV != "test")

# Where links in emails point (the Next.js site). Never derived from the
# request's Host header, which an attacker controls.
FRONTEND_URL = env.str("FRONTEND_URL", default="http://localhost:3000").rstrip("/")
if IS_PRODUCTION and not FRONTEND_URL.startswith("https://"):
    raise ImproperlyConfigured("FRONTEND_URL must be an https:// URL in production")

# Lifetimes of the single-use links sent by email.
EMAIL_VERIFICATION_TTL_HOURS = 24
PASSWORD_RESET_TTL_MINUTES = 30
EMAIL_CHANGE_TTL_HOURS = 1
# Invitations to join a business stop working after this many days.
INVITATION_TTL_DAYS = 7

# Sessions: server-side (database), so logout really ends them. Changing the
# password invalidates every other session of that user.
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7  # one week
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# Rate limits and temporary lockouts (core/accounts/ratelimit.py).
LOGIN_FAILURES_BEFORE_LOCKOUT = 5
LOGIN_LOCKOUT_SECONDS = 15 * 60
# How many reverse proxies in front of the API append to X-Forwarded-For.
# 0 = use the TCP peer address. Set it only to the exact number of proxies
# you control, otherwise clients can forge their IP. See docs/DEPLOYMENT.md.
TRUSTED_PROXY_HOPS = env.int("TRUSTED_PROXY_HOPS", default=0)

# --- Email ------------------------------------------------------------------
# EMAIL_URL selects the transport, e.g. smtp+tls://user:password@smtp.example.com:587
# (any SMTP provider such as Resend or Brevo). Development prints emails to
# the console; tests keep them in memory.

if DJANGO_ENV == "test":
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
else:
    _email = env.email_url("EMAIL_URL", default="consolemail://")
    if IS_PRODUCTION and _email["EMAIL_BACKEND"].endswith("console.EmailBackend"):
        raise ImproperlyConfigured("EMAIL_URL is required in production")
    EMAIL_BACKEND = _email["EMAIL_BACKEND"]
    EMAIL_HOST = _email.get("EMAIL_HOST", "")
    EMAIL_PORT = _email.get("EMAIL_PORT") or 25
    EMAIL_HOST_USER = _email.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = _email.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = bool(_email.get("EMAIL_USE_TLS", False))
    EMAIL_USE_SSL = bool(_email.get("EMAIL_USE_SSL", False))
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env.str("DEFAULT_FROM_EMAIL", default="ProfitPilot <no-reply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# "inline" sends during the request; "celery" hands sending to the worker.
# Use "celery" once a worker runs in the environment.
EMAIL_DELIVERY = env.str("EMAIL_DELIVERY", default="inline")
if EMAIL_DELIVERY not in {"inline", "celery"}:
    raise ImproperlyConfigured("EMAIL_DELIVERY must be 'inline' or 'celery'")
# Hard cap on emails sent per hour across the whole app, so a script hammering
# sign-up or reset cannot drain the provider's free quota.
EMAIL_HOURLY_LIMIT = env.int("EMAIL_HOURLY_LIMIT", default=100)

# --- Internationalisation ---------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# --- Static files -----------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if IS_PRODUCTION
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

# --- Object storage (S3-compatible: MinIO locally, Cloudflare R2 hosted) ----

STORAGE_ENDPOINT_URL = env.str("STORAGE_ENDPOINT_URL", default="http://localhost:9000")
STORAGE_REGION = env.str("STORAGE_REGION", default="auto")
STORAGE_BUCKET = env.str("STORAGE_BUCKET", default="profitpilot-local")
STORAGE_ACCESS_KEY_ID = env.str("STORAGE_ACCESS_KEY_ID", default="minioadmin")
STORAGE_SECRET_ACCESS_KEY = env.str("STORAGE_SECRET_ACCESS_KEY", default="minioadmin")
if IS_PRODUCTION and STORAGE_SECRET_ACCESS_KEY == "minioadmin":  # noqa: S105
    raise ImproperlyConfigured("Set real STORAGE_* credentials in production")
# Browsers upload files straight to storage with short-lived signed URLs, so
# the bucket needs a CORS rule for the site's origin (docs/DEPLOYMENT.md).
# Set this when the browser must reach storage at a different address than
# the API does (e.g. the API uses a Docker hostname). Defaults to the endpoint.
STORAGE_PUBLIC_ENDPOINT_URL = env.str("STORAGE_PUBLIC_ENDPOINT_URL", default="") or (
    STORAGE_ENDPOINT_URL
)

# --- Uploads and storage limits (M3) ----------------------------------------
# Every limit is checked on the server. See core/uploads/limits.py.

UPLOAD_MAX_FILE_MB = env.int("UPLOAD_MAX_FILE_MB", default=50)
UPLOAD_MAX_FILES_PER_UPLOAD = env.int("UPLOAD_MAX_FILES_PER_UPLOAD", default=20)
UPLOAD_MAX_ROWS_PER_SHEET = env.int("UPLOAD_MAX_ROWS_PER_SHEET", default=500_000)
UPLOAD_MAX_COLUMNS = env.int("UPLOAD_MAX_COLUMNS", default=200)
UPLOAD_MAX_SHEETS = env.int("UPLOAD_MAX_SHEETS", default=50)
# An .xlsx is a zip of XML files. Refuse workbooks that expand beyond this
# (zip bombs, and files too big for the server's memory to inspect).
UPLOAD_MAX_UNCOMPRESSED_MB = env.int("UPLOAD_MAX_UNCOMPRESSED_MB", default=400)
# Storage the app lets each business use, and all businesses together.
# Cloudflare R2's free tier is 10 GB a month, so the total stays below it.
STORAGE_BUSINESS_QUOTA_MB = env.int("STORAGE_BUSINESS_QUOTA_MB", default=1024)
STORAGE_TOTAL_QUOTA_MB = env.int("STORAGE_TOTAL_QUOTA_MB", default=9 * 1024)
# Warn the operators by email (and in the logs) when total usage passes this
# share of STORAGE_TOTAL_QUOTA_MB. At most once a day.
STORAGE_ALERT_PERCENT = env.int("STORAGE_ALERT_PERCENT", default=80)
# Who gets operational alerts such as "storage nearly full". Comma-separated.
OPS_ALERT_EMAILS: list[str] = env.list("OPS_ALERT_EMAILS", default=[])
# How background jobs run: "celery" queues them for the worker; "thread" runs
# them in a background thread of the web process, for hosts without a worker
# (Render's free plan). Jobs lost to a restart can be started again from the UI.
JOB_RUNNER = env.str("JOB_RUNNER", default="celery")
if JOB_RUNNER not in {"celery", "thread"}:
    raise ImproperlyConfigured("JOB_RUNNER must be 'celery' or 'thread'")
# Files whose upload was started but never finished are deleted after this.
UPLOAD_PENDING_TTL_HOURS = env.int("UPLOAD_PENDING_TTL_HOURS", default=24)
# Rows one validation reads into memory (about 1.3 KB each), across every
# mapped sheet. Keeps a data check inside a small instance's memory.
VALIDATION_MAX_ROWS = env.int("VALIDATION_MAX_ROWS", default=150_000)
# AI-assisted column matching (core/validation/ai_match.py): on when an
# Anthropic API key is set. Sends sheet and column names and a few sample
# values per column, only when our rules leave something unsure.
AI_MATCH_ENABLED = bool(env.str("ANTHROPIC_API_KEY", default="")) and DJANGO_ENV != "test"
AI_MATCH_MODEL = env.str("AI_MATCH_MODEL", default="claude-opus-5-5")
# Rows with errors are left out without asking when they are at most this
# share of all rows; above it the person decides (2026-12-08).
AUTO_EXCLUDE_MAX_SHARE = env.float("AUTO_EXCLUDE_MAX_SHARE", default=0.02)
AUTO_EXCLUDE_MAX_SLICE_SHARE = env.float("AUTO_EXCLUDE_MAX_SLICE_SHARE", default=0.05)

# Processing and reports (M5). A processing job is stopped after this long
# (Celery runner); the report facts of only the latest runs are kept.
PROCESS_TIME_LIMIT_SECONDS = env.int("PROCESS_TIME_LIMIT_SECONDS", default=900)
REPORT_RUNS_WITH_FACTS = env.int("REPORT_RUNS_WITH_FACTS", default=3)
REPORT_MAX_FACTS = env.int("REPORT_MAX_FACTS", default=400_000)

# --- Redis / Celery / cache -------------------------------------------------

REDIS_URL = env.str("REDIS_URL", default="redis://localhost:6379/0")

# The cache holds rate-limit counters and lockouts, so it must be shared by
# every API process: Redis everywhere except tests.
CACHES = {
    "default": (
        {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
        if DJANGO_ENV == "test"
        else {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "pp",
            "TIMEOUT": 300,
        }
    )
}
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = None  # job state lives in Postgres (Job rows), not Redis
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=DJANGO_ENV == "test")
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_TASK_SOFT_TIME_LIMIT = 14 * 60
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"

# --- API --------------------------------------------------------------------

API_DOCS_ENABLED = env.bool("API_DOCS_ENABLED", default=not IS_PRODUCTION)

# --- Security headers -------------------------------------------------------

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
# The browser fetches the CSRF token from /api/auth/csrf, so the cookie
# itself never needs to be readable by JavaScript.
CSRF_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if IS_PRODUCTION:
    # Render and Vercel terminate TLS and forward X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # Health checks from the host arrive over plain HTTP inside its network.
    SECURE_REDIRECT_EXEMPT = [r"^api/health(/ready)?$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # __Host- cookies are only accepted over HTTPS, for the exact host, on
    # path /: a sibling subdomain cannot set or overwrite them.
    SESSION_COOKIE_NAME = "__Host-sessionid"
    CSRF_COOKIE_NAME = "__Host-csrftoken"
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # Preloading is hard to undo, so opt in only once the final domain is settled.
    SECURE_HSTS_PRELOAD = False
    SILENCED_SYSTEM_CHECKS = ["security.W021"]

# --- Logging ----------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env.str("LOG_LEVEL", default="INFO")},
    # Security events (logins, failures, lockouts, password and email changes).
    # Never contains passwords, tokens or email addresses.
    "loggers": {"profitpilot.security": {"level": "INFO"}},
}
