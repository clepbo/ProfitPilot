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


def _client(*, public: bool = False) -> Any:
    """`public=True` signs URLs for the address browsers use to reach storage."""
    return boto3.client(
        "s3",
        endpoint_url=settings.STORAGE_PUBLIC_ENDPOINT_URL
        if public
        else settings.STORAGE_ENDPOINT_URL,
        region_name=settings.STORAGE_REGION,
        aws_access_key_id=settings.STORAGE_ACCESS_KEY_ID,
        aws_secret_access_key=settings.STORAGE_SECRET_ACCESS_KEY,
        config=Config(signature_version="s3v4"),
    )


def _check_key(business_id: uuid.UUID, key: str) -> None:
    """Refuse keys outside this business's prefix, so a key taken from another
    business's row can never be signed, read or deleted here."""
    if not key.startswith(business_prefix(business_id)) or ".." in key.split("/"):
        raise StorageKeyError("That file does not belong to this business.")


def signed_download_url(business_id: uuid.UUID, key: str, *, filename: str | None = None) -> str:
    """A short-lived GET URL for a key under this business's prefix."""
    _check_key(business_id, key)
    params: dict[str, str] = {"Bucket": settings.STORAGE_BUCKET, "Key": key}
    if filename:
        safe = re.sub(r"[^A-Za-z0-9._ -]", "_", filename)[:150]
        params["ResponseContentDisposition"] = f'attachment; filename="{safe}"'
    url: str = _client().generate_presigned_url(
        "get_object", Params=params, ExpiresIn=SIGNED_URL_SECONDS
    )
    return url


# The content type every upload is signed with. The real type is decided by
# reading the file on the server, never by what the browser claims.
UPLOAD_CONTENT_TYPE = "application/octet-stream"


def signed_upload(business_id: uuid.UUID, key: str, size: int) -> dict[str, Any]:
    """A short-lived PUT URL the browser uploads one file to. Content-Type
    and Content-Length are part of the signature, so the browser cannot send
    a different size than it declared (stores that check it); the server
    checks the stored size again when the upload is completed."""
    _check_key(business_id, key)
    url: str = _client(public=True).generate_presigned_url(
        "put_object",
        Params={
            "Bucket": settings.STORAGE_BUCKET,
            "Key": key,
            "ContentType": UPLOAD_CONTENT_TYPE,
            "ContentLength": size,
        },
        ExpiresIn=SIGNED_URL_SECONDS,
    )
    return {
        "method": "PUT",
        "url": url,
        "headers": {"Content-Type": UPLOAD_CONTENT_TYPE},
        "expires_in": SIGNED_URL_SECONDS,
    }


def stored_size(business_id: uuid.UUID, key: str) -> int | None:
    """Size of the stored object, or None if nothing was uploaded."""
    from botocore.exceptions import ClientError

    _check_key(business_id, key)
    try:
        head = _client().head_object(Bucket=settings.STORAGE_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise
    return int(head["ContentLength"])


def download(business_id: uuid.UUID, key: str, fileobj: Any) -> None:
    """Stream an object into an open binary file."""
    _check_key(business_id, key)
    _client().download_fileobj(settings.STORAGE_BUCKET, key, fileobj)


def delete(business_id: uuid.UUID, key: str) -> None:
    """Delete an object. Deleting a missing object is not an error."""
    _check_key(business_id, key)
    _client().delete_object(Bucket=settings.STORAGE_BUCKET, Key=key)
