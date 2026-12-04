from __future__ import annotations

import hashlib
from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client
from django.utils import timezone

from core.accounts.passwords import BreachedPasswordValidator, breach_count
from core.models import EmailToken, User
from core.tests.auth_helpers import PASSWORD, last_token, make_user, post, signed_in_client

pytestmark = pytest.mark.django_db

NEW_PASSWORD = "a brand new passphrase 77"


def test_reset_request_same_answer_for_unknown_email(client: Client) -> None:
    make_user()
    known = post(client, "/password-reset", {"email": "owner@example.com"})
    unknown = post(client, "/password-reset", {"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(mail.outbox) == 1


def test_reset_flow_changes_password_and_ends_other_sessions(client: Client) -> None:
    user = make_user()
    other_device = signed_in_client(user)
    post(client, "/password-reset", {"email": "owner@example.com"})
    token = last_token()
    response = post(client, "/password-reset/confirm", {"token": token, "password": NEW_PASSWORD})
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert other_device.get("/api/auth/me").status_code == 401
    assert mail.outbox[-1].subject == "Your ProfitPilot password was changed"
    # Single use.
    again = post(
        client, "/password-reset/confirm", {"token": token, "password": "x" + NEW_PASSWORD}
    )
    assert again.status_code == 400


def test_reset_token_expires(client: Client) -> None:
    make_user()
    post(client, "/password-reset", {"email": "owner@example.com"})
    EmailToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    response = post(
        client, "/password-reset/confirm", {"token": last_token(), "password": NEW_PASSWORD}
    )
    assert response.status_code == 400


def test_newer_reset_link_replaces_older(client: Client) -> None:
    make_user()
    post(client, "/password-reset", {"email": "owner@example.com"})
    first = last_token()
    post(client, "/password-reset", {"email": "owner@example.com"})
    second = last_token()
    assert first != second
    stale = post(client, "/password-reset/confirm", {"token": first, "password": NEW_PASSWORD})
    assert stale.status_code == 400
    fresh = post(client, "/password-reset/confirm", {"token": second, "password": NEW_PASSWORD})
    assert fresh.status_code == 200


def test_weak_password_does_not_burn_reset_link(client: Client) -> None:
    make_user()
    post(client, "/password-reset", {"email": "owner@example.com"})
    token = last_token()
    weak = post(client, "/password-reset/confirm", {"token": token, "password": "short"})
    assert weak.status_code == 400
    ok = post(client, "/password-reset/confirm", {"token": token, "password": NEW_PASSWORD})
    assert ok.status_code == 200


def test_reset_verifies_email_and_lifts_lockout(client: Client) -> None:
    user = make_user(verified=False)
    for i in range(5):
        post(client, "/login", {"email": user.email, "password": f"wrong {i} password"})
    post(client, "/password-reset", {"email": user.email})
    post(
        client,
        "/password-reset/confirm",
        {"token": last_token(user.email), "password": NEW_PASSWORD},
    )
    user.refresh_from_db()
    assert user.email_verified
    login = post(client, "/login", {"email": user.email, "password": NEW_PASSWORD})
    assert login.status_code == 200


def test_reset_rate_limited_per_email(client: Client) -> None:
    make_user()
    codes = [
        post(client, "/password-reset", {"email": "owner@example.com"}).status_code
        for _ in range(4)
    ]
    assert codes == [202, 202, 202, 429]


# --- Breached passwords ------------------------------------------------------------


def _sha1(value: str) -> str:
    return hashlib.sha1(value.encode(), usedforsecurity=False).hexdigest().upper()


class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body = body.encode()

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def test_breach_count_sends_only_hash_prefix() -> None:
    digest = _sha1("example-password")
    body = f"{digest[5:]}:42\r\n{'0' * 34}A:0"
    with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(body)) as urlopen:
        assert breach_count("example-password") == 42
    request = urlopen.call_args.args[0]
    assert request.full_url == f"https://api.pwnedpasswords.com/range/{digest[:5]}"
    assert request.get_header("Add-padding") == "true"


def test_padding_entries_are_not_matches() -> None:
    body = f"{_sha1('example-password')[5:]}:0"
    with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(body)):
        assert breach_count("example-password") == 0


def test_validator_rejects_breached_password(settings: object) -> None:
    settings.PWNED_PASSWORDS_ENABLED = True  # type: ignore[attr-defined]
    with (
        mock.patch("core.accounts.passwords.breach_count", return_value=3),
        pytest.raises(ValidationError, match="data breach"),
    ):
        BreachedPasswordValidator().validate("whatever")


def test_validator_fails_open_when_service_down(settings: object) -> None:
    settings.PWNED_PASSWORDS_ENABLED = True  # type: ignore[attr-defined]
    with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
        BreachedPasswordValidator().validate("a strong unique passphrase")


def test_register_rejects_breached_password(client: Client, settings: object) -> None:
    settings.PWNED_PASSWORDS_ENABLED = True  # type: ignore[attr-defined]
    with mock.patch("core.accounts.passwords.breach_count", return_value=12):
        response = post(client, "/register", {"email": "a@example.com", "password": PASSWORD})
    assert response.status_code == 400
    assert "breach" in response.json()["detail"]
    assert not User.objects.exists()
