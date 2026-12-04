"""Dependency checks used by the readiness endpoint and the deploy scripts."""

import logging
from collections.abc import Callable

import boto3
import redis
from botocore.config import Config
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)


def check_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def check_redis() -> None:
    client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
    try:
        client.ping()
    finally:
        client.close()


def check_storage() -> None:
    client = boto3.client(
        "s3",
        endpoint_url=settings.STORAGE_ENDPOINT_URL,
        region_name=settings.STORAGE_REGION,
        aws_access_key_id=settings.STORAGE_ACCESS_KEY_ID,
        aws_secret_access_key=settings.STORAGE_SECRET_ACCESS_KEY,
        config=Config(connect_timeout=2, read_timeout=2, retries={"max_attempts": 1}),
    )
    client.head_bucket(Bucket=settings.STORAGE_BUCKET)


CHECKS: dict[str, Callable[[], None]] = {
    "database": check_database,
    "redis": check_redis,
    "storage": check_storage,
}


def run_checks() -> dict[str, bool]:
    """Run every check. Details are logged server-side, never returned to callers."""
    results: dict[str, bool] = {}
    for name, check in CHECKS.items():
        try:
            check()
            results[name] = True
        except Exception:
            logger.exception("Readiness check %s failed", name)
            results[name] = False
    return results
