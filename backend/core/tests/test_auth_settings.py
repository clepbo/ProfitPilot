from __future__ import annotations

import pytest
from django.core import mail
from django.test import Client

from core.tests.auth_helpers import PASSWORD, last_token, make_user, post, signed_in_client

pytestmark = pytest.mark.django_db

NEW_PASSWORD = "a brand new passphrase 77"


def test_change_password_keeps_this_session_and_ends_others() -> None:
    user = make_user()
    this_device = signed_in_client(user)
    other_device = signed_in_client(user)
    response = post(
        this_device,
        "/account/password",
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 200
    assert this_device.get("/api/auth/me").status_code == 200
    assert other_device.get("/api/auth/me").status_code == 401
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert mail.outbox[-1].to == ["owner@example.com"]


def test_change_password_needs_current_password() -> None:
    user = make_user()
    client = signed_in_client(user)
    response = post(
        client,
        "/account/password",
        {"current_password": "wrong password", "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 400
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


def test_change_password_rejects_weak_password() -> None:
    client = signed_in_client(make_user())
    response = post(
        client, "/account/password", {"current_password": PASSWORD, "new_password": "short"}
    )
    assert response.status_code == 400


def test_change_password_invalidates_pending_reset_links(client: Client) -> None:
    user = make_user()
    post(client, "/password-reset", {"email": user.email})
    token = last_token()
    post(
        signed_in_client(user),
        "/account/password",
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    response = post(client, "/password-reset/confirm", {"token": token, "password": "x" * 20})
    assert response.status_code == 400


def test_change_email_requires_confirmation_from_new_address(client: Client) -> None:
    user = make_user()
    signed = signed_in_client(user)
    response = post(
        signed,
        "/account/email",
        {"current_password": PASSWORD, "new_email": "New.Owner@Example.com"},
    )
    assert response.status_code == 202
    user.refresh_from_db()
    assert user.email == "owner@example.com"  # unchanged until confirmed
    token = last_token("new.owner@example.com")
    assert post(client, "/verify-email", {"token": token}).status_code == 200
    user.refresh_from_db()
    assert user.email == "new.owner@example.com"
    assert mail.outbox[-1].to == ["owner@example.com"]  # old address is told
    assert "new.owner@example.com" in mail.outbox[-1].body


def test_change_email_to_taken_address_reveals_nothing() -> None:
    make_user("other@example.com")
    signed = signed_in_client(make_user())
    response = post(
        signed, "/account/email", {"current_password": PASSWORD, "new_email": "other@example.com"}
    )
    assert response.status_code == 202
    assert mail.outbox == []


def test_change_email_link_fails_if_address_taken_meanwhile(client: Client) -> None:
    signed = signed_in_client(make_user())
    post(signed, "/account/email", {"current_password": PASSWORD, "new_email": "new@example.com"})
    token = last_token()
    make_user("new@example.com")
    assert post(client, "/verify-email", {"token": token}).status_code == 400


def test_change_email_needs_current_password() -> None:
    signed = signed_in_client(make_user())
    response = post(
        signed, "/account/email", {"current_password": "nope", "new_email": "new@example.com"}
    )
    assert response.status_code == 400
    assert mail.outbox == []


def test_request_deletion_records_request_once() -> None:
    user = make_user()
    signed = signed_in_client(user)
    assert post(signed, "/account/deletion", {"current_password": PASSWORD}).status_code == 202
    assert post(signed, "/account/deletion", {"current_password": PASSWORD}).status_code == 202
    user.refresh_from_db()
    assert user.deletion_requested_at is not None
    assert len(mail.outbox) == 1
    assert signed.get("/api/auth/me").json()["deletion_requested_at"] is not None


def test_request_deletion_needs_current_password() -> None:
    user = make_user()
    signed = signed_in_client(user)
    assert post(signed, "/account/deletion", {"current_password": "nope"}).status_code == 400
    user.refresh_from_db()
    assert user.deletion_requested_at is None


def test_wrong_current_password_counts_toward_lockout(client: Client) -> None:
    signed = signed_in_client(make_user())
    for i in range(5):
        post(signed, "/account/deletion", {"current_password": f"wrong {i}"})
    login = post(client, "/login", {"email": "owner@example.com", "password": PASSWORD})
    assert login.status_code == 429


@pytest.mark.parametrize(
    "path",
    ["/logout", "/verify-email/resend", "/account/password", "/account/email", "/account/deletion"],
)
def test_signed_in_endpoints_reject_anonymous(client: Client, path: str) -> None:
    assert post(client, path, {}).status_code == 401


def test_password_change_cancels_pending_email_change(client: Client) -> None:
    """Someone who knew the old password can't finish an email change later."""
    user = make_user()
    signed = signed_in_client(user)
    post(signed, "/account/email", {"current_password": PASSWORD, "new_email": "x@example.com"})
    token = last_token("x@example.com")
    post(signed, "/account/password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert post(client, "/verify-email", {"token": token}).status_code == 400
    user.refresh_from_db()
    assert user.email == "owner@example.com"


def test_settings_refused_while_locked(client: Client) -> None:
    user = make_user()
    signed = signed_in_client(user)
    for i in range(5):
        post(client, "/login", {"email": user.email, "password": f"wrong {i} password"})
    response = post(signed, "/account/deletion", {"current_password": PASSWORD})
    assert response.status_code == 429
    user.refresh_from_db()
    assert user.deletion_requested_at is None
