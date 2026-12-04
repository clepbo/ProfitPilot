"""Production must refuse to start with unsafe or missing configuration."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]

PROD_ENV = {
    "DJANGO_ENV": "production",
    "DJANGO_SECRET_KEY": "x" * 64,
    "DJANGO_ALLOWED_HOSTS": "api.example.com",
    "DATABASE_URL": "postgres://app:pw@db.example.com:5432/app",
    "REDIS_URL": "rediss://default:pw@redis.example.com:6379",
    "STORAGE_ENDPOINT_URL": "https://example.r2.cloudflarestorage.com",
    "STORAGE_BUCKET": "bucket",
    "STORAGE_ACCESS_KEY_ID": "id",
    "STORAGE_SECRET_ACCESS_KEY": "real-secret",
    "FRONTEND_URL": "https://app.example.com",
    "EMAIL_URL": "smtp+tls://user:pw@smtp.example.com:587",
}

SCRIPT = (
    "import django, json; from django.conf import settings as s; django.setup();"
    "print(json.dumps({'debug': s.DEBUG, 'ssl': s.SECURE_SSL_REDIRECT,"
    " 'hsts': s.SECURE_HSTS_SECONDS, 'cookie': s.SESSION_COOKIE_SECURE,"
    " 'docs': s.API_DOCS_ENABLED, 'session': s.SESSION_COOKIE_NAME,"
    " 'sslmode': s.DATABASES['default']['OPTIONS'].get('sslmode')}))"
)


def _load(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    prefixes = ("DJANGO_", "DATABASE_", "EMAIL_", "FRONTEND_")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(prefixes)}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", SCRIPT],
        cwd=BACKEND,
        env={**clean, "DJANGO_SETTINGS_MODULE": "config.settings", **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_production_settings_are_hardened() -> None:
    result = _load({**PROD_ENV, "DJANGO_DEBUG": "true"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        '{"debug": false, "ssl": true, "hsts": 31536000, "cookie": true,'
        ' "docs": false, "session": "__Host-sessionid", "sslmode": "require"}'
    )


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"DJANGO_SECRET_KEY": ""}, "DJANGO_SECRET_KEY"),
        ({"DJANGO_SECRET_KEY": "short"}, "at least 50"),
        ({"DJANGO_ALLOWED_HOSTS": ""}, "DJANGO_ALLOWED_HOSTS"),
        ({"STORAGE_SECRET_ACCESS_KEY": "minioadmin"}, "STORAGE_"),
        ({"EMAIL_URL": ""}, "EMAIL_URL"),
        ({"FRONTEND_URL": "http://app.example.com"}, "FRONTEND_URL"),
    ],
)
def test_production_refuses_unsafe_config(override: dict[str, str], message: str) -> None:
    env = {**PROD_ENV, **override}
    env = {k: v for k, v in env.items() if v != ""}
    result = _load(env)
    assert result.returncode != 0
    assert message in result.stderr


def test_password_hasher_uses_owasp_argon2_parameters() -> None:
    from core.accounts.hashers import TunedArgon2PasswordHasher

    assert TunedArgon2PasswordHasher.algorithm == "argon2"
    assert TunedArgon2PasswordHasher.memory_cost >= 19 * 1024
    assert TunedArgon2PasswordHasher.time_cost >= 2
    hasher = TunedArgon2PasswordHasher()
    encoded = hasher.encode("correct horse battery", hasher.salt())
    assert hasher.verify("correct horse battery", encoded)
    assert not hasher.must_update(encoded)
