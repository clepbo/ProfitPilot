from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.test import Client

from core.models import User
from core.tests.auth_helpers import make_user, signed_in_client


def link_part(link: str, key: str = "token") -> str:
    """A value from an invitation link's #fragment (token or email)."""
    return parse_qs(urlsplit(link).fragment)[key][0]


def call(client: Client, method: str, path: str, data: dict[str, Any] | None = None) -> Any:
    fn = getattr(client, method.lower())
    if method.upper() in {"GET"}:
        return fn(f"/api{path}")
    return fn(f"/api{path}", data or {}, content_type="application/json")


def create_business(
    client: Client, name: str = "Acme Ltd", industry: str | None = "restaurant"
) -> dict[str, Any]:
    """A new business. Unless `industry` is None it has been through
    onboarding as a multi-outlet restaurant, the module the fixtures test."""
    response = call(
        client,
        "POST",
        "/businesses",
        {"name": name, "currency": "NGN", "timezone": "Africa/Lagos"},
    )
    assert response.status_code == 201, response.content
    data: dict[str, Any] = response.json()
    if industry is not None:
        profile = call(
            client,
            "PUT",
            f"/b/{data['id']}/profile",
            {"industry": industry, "answers": {"locations": "few"}},
        )
        assert profile.status_code == 200, profile.content
        data.update(industry=industry, onboarded=True)
    return data


def owner_with_business(
    email: str = "owner@example.com", name: str = "Acme Ltd"
) -> tuple[User, Client, dict[str, Any]]:
    user = make_user(email)
    client = signed_in_client(user)
    return user, client, create_business(client, name)


def invite_and_join(
    owner_client: Client, business_id: str, email: str, role: str
) -> tuple[User, Client]:
    response = call(
        owner_client, "POST", f"/b/{business_id}/invitations", {"email": email, "role": role}
    )
    assert response.status_code == 201, response.content
    user = make_user(email)
    client = signed_in_client(user)
    token = link_part(response.json()["invite_link"])
    accepted = call(client, "POST", "/invitations/accept", {"token": token})
    assert accepted.status_code == 200, accepted.content
    return user, client
