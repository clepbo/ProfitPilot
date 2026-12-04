from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone

from core.models import EmailToken, User
from core.tests.auth_helpers import PASSWORD, last_token, make_user, post, signed_in_client

pytestmark = pytest.mark.django_db


def test_register_creates_unverified_user_and_sends_link(client: Client) -> None:
    response = post(
        client,
        "/register",
        {"email": " New@Example.com ", "password": PASSWORD, "full_name": "Ọlá Adé"},
    )
    assert response.status_code == 202
    user = User.objects.get()
    assert user.email == "new@example.com"
    assert user.full_name == "Ọlá Adé"
    assert not user.email_verified
    assert user.password.startswith("md5$")  # hashed (fast hasher in tests)
    assert mail.outbox[0].to == ["new@example.com"]
    assert "/verify-email#token=" in mail.outbox[0].body
    # Only the hash of the token is stored.
    raw = last_token()
    assert not EmailToken.objects.filter(token_hash=raw).exists()


def test_register_existing_email_gives_same_answer_and_creates_nothing(client: Client) -> None:
    make_user("taken@example.com")
    response = post(client, "/register", {"email": "TAKEN@example.com", "password": PASSWORD})
    assert response.status_code == 202
    assert response.json() == {"detail": "Check your email for a link to confirm your address."}
    assert User.objects.count() == 1
    assert mail.outbox[0].subject == "Someone tried to sign up with your email"


@pytest.mark.parametrize(
    "password",
    ["short", "123456789012345", "password12345", "owner@example.com"],
)
def test_register_rejects_weak_passwords(client: Client, password: str) -> None:
    response = post(client, "/register", {"email": "owner@example.com", "password": password})
    assert response.status_code == 400
    assert not User.objects.exists()


def test_weak_password_rejected_even_when_email_exists(client: Client) -> None:
    """Password rules apply first, so they can't reveal whether an account exists."""
    make_user("taken@example.com")
    response = post(client, "/register", {"email": "taken@example.com", "password": "short"})
    assert response.status_code == 400


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "x" * 250 + "@example.com"])
def test_register_rejects_invalid_email(client: Client, email: str) -> None:
    response = post(client, "/register", {"email": email, "password": PASSWORD})
    assert response.status_code == 422


def test_register_rejects_control_characters_in_name(client: Client) -> None:
    response = post(
        client,
        "/register",
        {"email": "a@example.com", "password": PASSWORD, "full_name": "Bad\r\nBcc: x"},
    )
    assert response.status_code == 422


def test_register_ignores_privileged_fields(client: Client) -> None:
    post(
        client,
        "/register",
        {"email": "a@example.com", "password": PASSWORD, "is_staff": True, "is_superuser": True},
    )
    user = User.objects.get()
    assert not user.is_staff
    assert not user.is_superuser


def test_verify_email_link_works_once(client: Client) -> None:
    post(client, "/register", {"email": "new@example.com", "password": PASSWORD})
    token = last_token()
    assert post(client, "/verify-email", {"token": token}).status_code == 200
    assert User.objects.get().email_verified
    second = post(client, "/verify-email", {"token": token})
    assert second.status_code == 400


def test_verify_email_rejects_expired_and_unknown_tokens(client: Client) -> None:
    post(client, "/register", {"email": "new@example.com", "password": PASSWORD})
    token = last_token()
    EmailToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert post(client, "/verify-email", {"token": token}).status_code == 400
    assert post(client, "/verify-email", {"token": "nope"}).status_code == 400
    assert not User.objects.get().email_verified


def test_resend_replaces_old_link(client: Client) -> None:
    user = make_user("new@example.com", verified=False)
    signed = signed_in_client(user)
    assert post(signed, "/verify-email/resend").status_code == 202
    first = last_token()
    assert post(signed, "/verify-email/resend").status_code == 202
    second = last_token()
    assert post(client, "/verify-email", {"token": first}).status_code == 400
    assert post(client, "/verify-email", {"token": second}).status_code == 200


def test_resend_is_rate_limited(client: Client) -> None:
    signed = signed_in_client(make_user("new@example.com", verified=False))
    codes = [post(signed, "/verify-email/resend").status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


def test_register_rate_limited_per_ip(client: Client) -> None:
    for i in range(10):
        post(client, "/register", {"email": f"u{i}@example.com", "password": PASSWORD})
    response = post(client, "/register", {"email": "u99@example.com", "password": PASSWORD})
    assert response.status_code == 429
    assert response["Retry-After"]


def test_unverified_user_cannot_use_verified_endpoints() -> None:
    signed = signed_in_client(make_user("new@example.com", verified=False))
    response = post(signed, "/account/deletion", {"current_password": PASSWORD})
    assert response.status_code == 403
    assert "verify" in response.json()["detail"].lower()


def test_email_quota_caps_outgoing_mail(client: Client, settings: object) -> None:
    settings.EMAIL_HOURLY_LIMIT = 2  # type: ignore[attr-defined]
    for i in range(3):
        post(client, "/register", {"email": f"u{i}@example.com", "password": PASSWORD})
    assert len(mail.outbox) == 2


def test_password_minimum_is_eight_characters(client: Client) -> None:
    too_short = post(client, "/register", {"email": "a@example.com", "password": "Qz7#mwL"})
    assert too_short.status_code == 400
    assert "at least 8" in too_short.json()["detail"]
    ok = post(client, "/register", {"email": "a@example.com", "password": "Qz7#mwLp"})
    assert ok.status_code == 202
