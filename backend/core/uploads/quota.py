"""Storage quota: per business and for the whole bucket.

The hosted bucket (Cloudflare R2) is free up to 10 GB a month and has no
hard spending cap, so the app enforces its own ceiling. Bytes are reserved
when an upload starts, using the size the browser declared (the stored size
must match it), and released when a file is removed.

* Per business: the sum of its files, read under RLS.
* Total: one counter row (core.StorageUsage), changed with a single
  conditional UPDATE so two uploads can't both squeeze past the limit.

When the total passes STORAGE_ALERT_PERCENT, operators are emailed (at most
once a day) and an error is logged.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.models import Sum
from django.utils import timezone
from django.utils.html import escape, linebreaks

from core.models import SourceFile, StorageUsage

logger = logging.getLogger("profitpilot.storage")
MB = 1024 * 1024
ALERT_CACHE_KEY = "storage-alert-sent"
FULL_CACHE_KEY = "storage-full-alert-sent"


class QuotaExceeded(Exception):
    """Shown to the user as-is."""


def business_bytes_used() -> int:
    """Bytes used by the active business (call inside its tenancy scope)."""
    files = SourceFile.objects.exclude(status=SourceFile.Status.REJECTED)
    total = files.aggregate(total=Sum("size_bytes"))["total"]
    return int(total or 0)


def total_bytes_used() -> int:
    row = StorageUsage.objects.filter(pk=1).values_list("bytes_used", flat=True).first()
    return int(row or 0)


def business_limit() -> int:
    return int(settings.STORAGE_BUSINESS_QUOTA_MB) * MB


def total_limit() -> int:
    return int(settings.STORAGE_TOTAL_QUOTA_MB) * MB


def reserve(size: int) -> None:
    """Reserve `size` bytes for the active business, or raise QuotaExceeded.
    Call inside the business's transaction, before creating the file row."""
    if business_bytes_used() + size > business_limit():
        raise QuotaExceeded(
            f"This business has used its {settings.STORAGE_BUSINESS_QUOTA_MB:,} MB of file "
            "storage. Remove old uploads to make room."
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE core_storageusage SET bytes_used = bytes_used + %s, updated_at = now()"
            " WHERE id = 1 AND bytes_used + %s <= %s RETURNING bytes_used",
            [size, size, total_limit()],
        )
        row = cursor.fetchone()
    if row is None:
        logger.error("storage.full total_limit_mb=%s", settings.STORAGE_TOTAL_QUOTA_MB)
        _alert(total_bytes_used(), throttle=(FULL_CACHE_KEY, 60 * 60))
        raise QuotaExceeded(
            "ProfitPilot's file storage is full right now. We've been alerted; please try "
            "again later."
        )
    maybe_alert(int(row[0]))


def release(size: int) -> None:
    if size <= 0:
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE core_storageusage SET bytes_used = GREATEST(bytes_used - %s, 0),"
            " updated_at = now() WHERE id = 1",
            [size],
        )


def maybe_alert(used: int) -> None:
    if used * 100 >= total_limit() * settings.STORAGE_ALERT_PERCENT:
        _alert(used)


def _alert(used: int, *, throttle: tuple[str, int] = (ALERT_CACHE_KEY, 24 * 60 * 60)) -> None:
    percent = round(used * 100 / max(total_limit(), 1))
    logger.error(
        "storage.nearly_full used_mb=%s limit_mb=%s percent=%s",
        used // MB,
        settings.STORAGE_TOTAL_QUOTA_MB,
        percent,
    )
    # cache.add is atomic: only one process sends the email for each period.
    cache_name, period = throttle
    if not cache.add(cache_name, timezone.now().isoformat(), period):
        return
    from core.accounts.emails import deliver

    subject = f"ProfitPilot storage is {percent}% full"
    text = (
        f"File storage is at {used // MB:,} MB of the {settings.STORAGE_TOTAL_QUOTA_MB:,} MB "
        f"limit set for ProfitPilot ({percent}%).\n\n"
        "The limit keeps the bucket inside the hosting plan's free allowance. When it is "
        "reached, new uploads are refused. To make room, delete old uploads, or raise "
        "STORAGE_TOTAL_QUOTA_MB after checking the storage plan.\n"
    )
    for address in settings.OPS_ALERT_EMAILS:
        try:
            deliver(address, subject, text, linebreaks(escape(text)))
        except Exception:
            logger.exception("storage.alert_email_failed")
