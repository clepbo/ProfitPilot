from __future__ import annotations

import re
from typing import Any

from django.core import mail
from django.test import Client

from core.models import User

PASSWORD = "correct horse battery staple 42"
TOKEN_RE = re.compile(r"#token=([A-Za-z0-9_\-]+)")


def post(client: Client, path: str, data: dict[str, Any] | None = None) -> Any:
    return client.post(f"/api/auth{path}", data or {}, content_type="application/json")


def last_token(to: str | None = None) -> str:
    messages = [m for m in mail.outbox if to is None or to in m.to]
    assert messages, "no email sent"
    match = TOKEN_RE.search(str(messages[-1].body))
    assert match, messages[-1].body
    return match.group(1)


def make_user(email: str = "owner@example.com", *, verified: bool = True) -> User:
    from django.utils import timezone

    return User.objects.create_user(
        email,
        PASSWORD,
        full_name="Ada Owner",
        email_verified_at=timezone.now() if verified else None,
    )


def signed_in_client(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client
