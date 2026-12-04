from __future__ import annotations

from typing import Any

import pytest
from django.contrib.sessions.models import Session
from django.core import mail
from django.test import Client

from core.tests.auth_helpers import PASSWORD, make_user, post

pytestmark = pytest.mark.django_db


def login(client: Client, email: str = "owner@example.com", password: str = PASSWORD) -> Any:
    return post(client, "/login", {"email": email, "password": password})


def test_login_sets_session_and_me_works(client: Client) -> None:
    user = make_user()
    response = login(client, "OWNER@example.com")
    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"
    assert response.json()["email_verified"] is True
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == str(user.pk)


def test_session_cookie_is_httponly_and_lax(client: Client) -> None:
    make_user()
    response = login(client)
    cookie = response.cookies["sessionid"]
    assert cookie["httponly"]
    assert cookie["samesite"] == "Lax"


def test_login_rotates_session_key(client: Client) -> None:
    make_user()
    client.get("/api/auth/csrf")
    client.session.save()
    before = client.session.session_key
    login(client)
    assert client.session.session_key != before


def test_wrong_password_and_unknown_email_look_the_same(client: Client) -> None:
    make_user()
    wrong = login(client, password="wrong password 123")
    unknown = login(client, email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_requires_login(client: Client) -> None:
    assert client.get("/api/auth/me").status_code == 401


def test_inactive_user_cannot_login(client: Client) -> None:
    user = make_user()
    user.is_active = False
    user.save()
    assert login(client).status_code == 401


def test_logout_deletes_server_session_so_replay_fails(client: Client) -> None:
    make_user()
    login(client)
    stolen = client.cookies["sessionid"].value
    assert post(client, "/logout").status_code == 204
    assert not Session.objects.filter(session_key=stolen).exists()
    replay = Client()
    replay.cookies["sessionid"] = stolen
    assert replay.get("/api/auth/me").status_code == 401


def test_lockout_after_repeated_failures_and_owner_is_emailed(client: Client) -> None:
    make_user()
    codes = [login(client, password=f"wrong password {i}").status_code for i in range(5)]
    assert codes == [401] * 5
    # Even the right password is refused while locked.
    locked = login(client)
    assert locked.status_code == 429
    assert int(locked["Retry-After"]) == 15 * 60
    assert [m.subject for m in mail.outbox] == [
        "Sign-in to ProfitPilot paused after failed attempts"
    ]


def test_lockout_also_applies_to_unknown_emails(client: Client) -> None:
    """Otherwise the lockout would reveal which emails have accounts."""
    for i in range(5):
        login(client, email="nobody@example.com", password=f"wrong {i} password")
    assert login(client, email="nobody@example.com").status_code == 429
    assert mail.outbox == []


def test_successful_login_resets_failure_count(client: Client) -> None:
    make_user()
    for i in range(4):
        login(client, password=f"wrong password {i}")
    assert login(client).status_code == 200
    for i in range(4):
        login(Client(), password=f"wrong password {i}")
    assert login(Client()).status_code == 200


def test_login_rate_limited_per_ip(client: Client) -> None:
    for i in range(30):
        login(client, email=f"u{i}@example.com")
    assert login(client, email="other@example.com").status_code == 429


def test_unverified_user_can_sign_in_but_is_flagged(client: Client) -> None:
    make_user(verified=False)
    response = login(client)
    assert response.status_code == 200
    assert response.json()["email_verified"] is False


# --- CSRF -----------------------------------------------------------------------


def test_login_without_csrf_token_is_refused() -> None:
    make_user()
    client = Client(enforce_csrf_checks=True)
    assert login(client).status_code == 403


def test_login_with_csrf_token_succeeds() -> None:
    make_user()
    client = Client(enforce_csrf_checks=True)
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/auth/login",
        {"email": "owner@example.com", "password": PASSWORD},
        content_type="application/json",
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 200


def test_signed_in_post_without_csrf_is_refused() -> None:
    user = make_user()
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    response = client.post("/api/auth/logout")
    assert response.status_code == 403
    assert client.get("/api/auth/me").status_code == 200  # still signed in


def test_cross_origin_post_is_refused_over_https() -> None:
    make_user()
    client = Client(enforce_csrf_checks=True)
    token = client.get("/api/auth/csrf", secure=True).json()["csrf_token"]
    response = client.post(
        "/api/auth/login",
        {"email": "owner@example.com", "password": PASSWORD},
        content_type="application/json",
        secure=True,
        headers={"X-CSRFToken": token, "Origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_api_responses_are_not_cached(client: Client) -> None:
    make_user()
    login(client)
    assert "no-store" in client.get("/api/auth/me")["Cache-Control"]
