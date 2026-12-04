"""Single-use, expiring email tokens, stored only as hashes."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterable
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import EmailToken, User

Purpose = EmailToken.Purpose


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _ttl(purpose: str) -> timedelta:
    if purpose == Purpose.VERIFY_EMAIL:
        return timedelta(hours=settings.EMAIL_VERIFICATION_TTL_HOURS)
    if purpose == Purpose.RESET_PASSWORD:
        return timedelta(minutes=settings.PASSWORD_RESET_TTL_MINUTES)
    return timedelta(hours=settings.EMAIL_CHANGE_TTL_HOURS)


def invalidate(user: User, purposes: Iterable[str]) -> None:
    EmailToken.objects.filter(user=user, purpose__in=list(purposes), used_at__isnull=True).update(
        used_at=timezone.now()
    )


def issue(user: User, purpose: str, *, new_email: str = "") -> str:
    """Create a token and return the raw value (only ever put in the email).
    Any older unused token of the same purpose stops working."""
    raw = secrets.token_urlsafe(32)
    now = timezone.now()
    with transaction.atomic():
        invalidate(user, [purpose])
        EmailToken.objects.create(
            user=user,
            purpose=purpose,
            token_hash=_hash(raw),
            new_email=new_email,
            created_at=now,
            expires_at=now + _ttl(purpose),
        )
    return raw


def peek(raw: str, purposes: Iterable[str]) -> EmailToken | None:
    """The token if it is currently usable, without using it up. Lets an
    endpoint validate the rest of the request before spending the link."""
    if not raw or len(raw) > 128:
        return None
    return (
        EmailToken.objects.select_related("user")
        .filter(
            token_hash=_hash(raw),
            purpose__in=list(purposes),
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )


def consume(raw: str, purposes: Iterable[str]) -> EmailToken | None:
    """Mark the token used and return it, or None if it is unknown, expired,
    already used or of another purpose. The conditional UPDATE makes two
    simultaneous uses of one link succeed at most once."""
    if not raw or len(raw) > 128:
        return None
    now = timezone.now()
    token_hash = _hash(raw)
    claimed = EmailToken.objects.filter(
        token_hash=token_hash,
        purpose__in=list(purposes),
        used_at__isnull=True,
        expires_at__gt=now,
    ).update(used_at=now)
    if claimed != 1:
        return None
    return EmailToken.objects.select_related("user").get(token_hash=token_hash)
