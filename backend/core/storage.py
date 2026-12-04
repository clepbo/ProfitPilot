"""Private object storage, one prefix per business.

Every object key starts with `businesses/{business_id}/`. Files are never
public: callers check membership first (core.workspaces.access), then hand
out a download URL that is signed for a few minutes and only for a key under
that business's prefix.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import boto3
from botocore.config import Config
from django.conf import settings

SIGNED_URL_SECONDS = 300
_SAFE_PART = re.compile(r"^[A-Za-z0-9._-]{1,200}$")


class StorageKeyError(ValueError):
    pass


def business_prefix(business_id: uuid.UUID) -> str:
    return f"businesses/{business_id}/"


def business_key(business_id: uuid.UUID, *parts: str) -> str:
    """Build a key under the business's prefix. Each part is one path
    segment of safe characters, so no '..' or '/' can escape the prefix."""
    if not parts:
        raise StorageKeyError("A storage key needs at least one part.")
    for part in parts:
        if not _SAFE_PART.match(part) or part in {".", ".."}:
            raise StorageKeyError(f"Unsafe storage key part: {part!r}")
    return business_prefix(business_id) + "/".join(parts)


def _client() -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.STORAGE_ENDPOINT_URL,
        region_name=settings.STORAGE_REGION,
        aws_access_key_id=settings.STORAGE_ACCESS_KEY_ID,
        aws_secret_access_key=settings.STORAGE_SECRET_ACCESS_KEY,
        config=Config(signature_version="s3v4"),
    )


def signed_download_url(business_id: uuid.UUID, key: str, *, filename: str | None = None) -> str:
    """A short-lived GET URL. Refuses keys outside this business's prefix,
    so a key taken from another business's row can never be signed here."""
    if not key.startswith(business_prefix(business_id)) or ".." in key.split("/"):
        raise StorageKeyError("That file does not belong to this business.")
    params: dict[str, str] = {"Bucket": settings.STORAGE_BUCKET, "Key": key}
    if filename:
        safe = re.sub(r"[^A-Za-z0-9._ -]", "_", filename)[:150]
        params["ResponseContentDisposition"] = f'attachment; filename="{safe}"'
    url: str = _client().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=SIGNED_URL_SECONDS
    )
    return url
