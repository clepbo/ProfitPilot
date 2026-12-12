from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone

from core.models import AuditEvent, Invitation, Role
from core.tests.auth_helpers import make_user, signed_in_client
from core.tests.workspace_helpers import (
    call,
    invite_and_join,
    link_part,
    owner_with_business,
)
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db


# --- Creating and listing businesses ----------------------------------------------


def test_verified_user_creates_business_and_becomes_owner() -> None:
    _, client, business = owner_with_business()
    assert business["name"] == "Acme Ltd"
    assert business["currency"] == "NGN"
    assert business["timezone"] == "Africa/Lagos"
    assert business["role"] == "owner"
    assert "manage_members" in business["permissions"]

    listed = call(client, "GET", "/businesses").json()
    assert [b["id"] for b in listed] == [business["id"]]


def test_unverified_user_cannot_create_business() -> None:
    client = signed_in_client(make_user("new@example.com", verified=False))
    response = call(
        client, "POST", "/businesses", {"name": "X", "currency": "NGN", "timezone": "UTC"}
    )
    assert response.status_code == 403


def test_signed_out_requests_are_rejected() -> None:
    from django.test import Client

    assert Client().get("/api/businesses").status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "  ", "currency": "NGN", "timezone": "UTC"},
        {"name": "Acme", "currency": "XXX", "timezone": "UTC"},
        {"name": "Acme", "currency": "NGN", "timezone": "Mars/Base"},
        {"name": "Ac\x00me", "currency": "NGN", "timezone": "UTC"},
    ],
)
def test_business_fields_are_validated(payload: dict[str, str]) -> None:
    client = signed_in_client(make_user())
    assert call(client, "POST", "/businesses", payload).status_code == 422


def test_currency_is_normalised() -> None:
    client = signed_in_client(make_user())
    response = call(
        client, "POST", "/businesses", {"name": "A", "currency": "gbp", "timezone": "Europe/London"}
    )
    assert response.json()["currency"] == "GBP"


def test_switcher_lists_every_business_of_the_user_with_its_role() -> None:
    _, owner_client, first = owner_with_business("a@example.com", "Bravo")
    _, other_client, second = owner_with_business("b@example.com", "Alpha")
    _, member_client = invite_and_join(owner_client, first["id"], "m@example.com", "viewer")
    call(
        other_client,
        "POST",
        f"/b/{second['id']}/invitations",
        {"email": "m@example.com", "role": "analyst"},
    )
    mine = call(member_client, "GET", "/invitations").json()
    call(member_client, "POST", f"/invitations/{mine[0]['id']}/accept")

    listed = call(member_client, "GET", "/businesses").json()
    assert [(b["name"], b["role"]) for b in listed] == [("Alpha", "analyst"), ("Bravo", "viewer")]


def test_owner_updates_business_settings() -> None:
    _, client, business = owner_with_business()
    response = call(
        client, "PATCH", f"/b/{business['id']}", {"name": "Acme Foods", "currency": "USD"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Acme Foods"
    assert response.json()["currency"] == "USD"
    assert response.json()["timezone"] == "Africa/Lagos"


# --- Role permission matrix ------------------------------------------------------


@pytest.mark.parametrize("role", ["manager", "analyst", "viewer"])
def test_non_owners_cannot_manage_business_or_members(role: str) -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    _, client = invite_and_join(owner_client, bid, f"{role}@example.com", role)

    assert call(client, "GET", f"/b/{bid}").json()["role"] == role
    assert call(client, "GET", f"/b/{bid}/members").status_code == 200
    assert call(client, "PATCH", f"/b/{bid}", {"name": "Hijacked"}).status_code == 403
    assert (
        call(
            client, "POST", f"/b/{bid}/invitations", {"email": "x@example.com", "role": "owner"}
        ).status_code
        == 403
    )
    members = call(client, "GET", f"/b/{bid}/members").json()
    owner_id = next(m["id"] for m in members["members"] if m["role"] == "owner")
    assert (
        call(client, "PATCH", f"/b/{bid}/members/{owner_id}", {"role": "viewer"}).status_code == 403
    )
    assert call(client, "DELETE", f"/b/{bid}/members/{owner_id}").status_code == 403
    assert call(client, "GET", f"/b/{bid}/audit").status_code == 403
    # Non-owners don't see pending invitations (they hold email addresses).
    assert members["invitations"] == []


def test_permission_matrix_matches_prd() -> None:
    from core.workspaces.permissions import Perm, allows

    assert all(allows(Role.OWNER, p) for p in Perm)
    assert allows(Role.ANALYST, Perm.MANAGE_DATASETS)
    assert allows(Role.ANALYST, Perm.GENERATE_REPORTS)
    assert not allows(Role.MANAGER, Perm.MANAGE_DATASETS)
    assert allows(Role.MANAGER, Perm.GENERATE_REPORTS)
    assert allows(Role.VIEWER, Perm.VIEW_REPORTS)
    assert not allows(Role.VIEWER, Perm.GENERATE_REPORTS)
    for role in (Role.MANAGER, Role.ANALYST, Role.VIEWER):
        assert not allows(role, Perm.MANAGE_MEMBERS)
        assert not allows(role, Perm.MANAGE_BUSINESS)
    assert not allows("unknown", Perm.VIEW_WORKSPACE)


# --- Members ---------------------------------------------------------------------


def _members(client: Client, bid: str) -> list[dict[str, Any]]:
    members: list[dict[str, Any]] = call(client, "GET", f"/b/{bid}/members").json()["members"]
    return members


def test_owner_changes_role_and_removes_member() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    _, member_client = invite_and_join(owner_client, bid, "m@example.com", "viewer")
    mid = next(m["id"] for m in _members(owner_client, bid) if m["email"] == "m@example.com")

    response = call(owner_client, "PATCH", f"/b/{bid}/members/{mid}", {"role": "analyst"})
    assert response.status_code == 200
    assert call(member_client, "GET", f"/b/{bid}").json()["role"] == "analyst"

    assert call(owner_client, "DELETE", f"/b/{bid}/members/{mid}").status_code == 204
    assert call(member_client, "GET", f"/b/{bid}").status_code == 404
    assert call(member_client, "GET", "/businesses").json() == []


def test_business_always_keeps_an_owner() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    me = _members(owner_client, bid)[0]
    assert (
        call(owner_client, "PATCH", f"/b/{bid}/members/{me['id']}", {"role": "viewer"}).status_code
        == 400
    )
    assert call(owner_client, "DELETE", f"/b/{bid}/members/{me['id']}").status_code == 400

    # With a second owner, the first may step down or leave.
    invite_and_join(owner_client, bid, "co@example.com", "owner")
    assert (
        call(owner_client, "PATCH", f"/b/{bid}/members/{me['id']}", {"role": "viewer"}).status_code
        == 200
    )


def test_member_can_leave() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    _, client = invite_and_join(owner_client, bid, "v@example.com", "viewer")
    mine = next(m for m in _members(client, bid) if m["is_you"])
    assert call(client, "DELETE", f"/b/{bid}/members/{mine['id']}").status_code == 204
    assert call(client, "GET", f"/b/{bid}").status_code == 404


def test_invalid_role_is_rejected() -> None:
    _, owner_client, business = owner_with_business()
    response = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "x@example.com", "role": "admin"},
    )
    assert response.status_code == 422


# --- Invitations -----------------------------------------------------------------


def test_invitation_email_and_link(django_capture_on_commit_callbacks: Any) -> None:
    _, owner_client, business = owner_with_business()
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = call(
            owner_client,
            "POST",
            f"/b/{business['id']}/invitations",
            {"email": "New.Person@Example.com", "role": "analyst"},
        )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.person@example.com"
    assert "#token=" in body["invite_link"]
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["new.person@example.com"]
    assert body["invite_link"] in str(mail.outbox[0].body)
    assert "Acme Ltd" in mail.outbox[0].subject


def test_invitation_only_works_for_the_invited_address() -> None:
    _, owner_client, business = owner_with_business()
    link = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "invited@example.com", "role": "viewer"},
    ).json()["invite_link"]
    token = link_part(link)

    stranger = signed_in_client(make_user("stranger@example.com"))
    assert call(stranger, "POST", "/invitations/accept", {"token": token}).status_code == 400
    assert call(stranger, "GET", f"/b/{business['id']}").status_code == 404

    invited = signed_in_client(make_user("invited@example.com"))
    assert call(invited, "POST", "/invitations/accept", {"token": token}).status_code == 200
    # Single use.
    assert call(invited, "POST", "/invitations/accept", {"token": token}).status_code == 400


def test_signed_in_unconfirmed_invitee_is_confirmed_by_the_link() -> None:
    """Someone who signed up but never got the confirmation email can still
    accept: the invitation link for their address confirms it."""
    _, owner_client, business = owner_with_business()
    link = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "late@example.com", "role": "viewer"},
    ).json()["invite_link"]
    user = make_user("late@example.com", verified=False)
    client = signed_in_client(user)
    response = call(client, "POST", "/invitations/accept", {"token": link_part(link)})
    assert response.status_code == 200, response.content
    user.refresh_from_db()
    assert user.email_verified
    assert call(client, "GET", f"/b/{business['id']}").status_code == 200


def test_unconfirmed_user_cannot_use_another_addresses_link() -> None:
    _, owner_client, business = owner_with_business()
    link = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "invited@example.com", "role": "viewer"},
    ).json()["invite_link"]
    user = make_user("other@example.com", verified=False)
    client = signed_in_client(user)
    response = call(client, "POST", "/invitations/accept", {"token": link_part(link)})
    assert response.status_code == 400
    user.refresh_from_db()
    assert not user.email_verified


# --- New people joining from the link ----------------------------------------


def _invite(owner_client: Client, business_id: str, email: str, role: str = "analyst") -> str:
    response = call(
        owner_client, "POST", f"/b/{business_id}/invitations", {"email": email, "role": role}
    )
    assert response.status_code == 201, response.content
    link: str = response.json()["invite_link"]
    return link


def _link_body(link: str, **extra: str) -> dict[str, str]:
    return {"token": link_part(link), "email": link_part(link, "email"), **extra}


def test_link_carries_the_invited_address() -> None:
    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "New.Person@Example.com")
    assert link_part(link, "email") == "new.person@example.com"


def test_preview_shows_who_invited_them_without_signing_in() -> None:
    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com")
    response = call(Client(), "POST", "/invitations/preview", _link_body(link))
    assert response.status_code == 200, response.content
    assert response.json() == {
        "email": "new@example.com",
        "business_name": "Acme Ltd",
        "inviter_name": "Ada Owner",
        "role": "analyst",
        "has_account": False,
    }
    make_user("new@example.com")
    assert call(Client(), "POST", "/invitations/preview", _link_body(link)).json()["has_account"]


@pytest.mark.parametrize(
    "tamper",
    [
        {"token": "not-the-token"},
        {"email": "someone.else@example.com"},
    ],
)
def test_preview_and_join_need_the_real_token_and_address(tamper: dict[str, str]) -> None:
    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com")
    body = {**_link_body(link), **tamper}
    assert call(Client(), "POST", "/invitations/preview", body).status_code == 400
    joined = call(
        Client(),
        "POST",
        "/invitations/join",
        {**body, "full_name": "New Person", "password": "correct horse battery staple 42"},
    )
    assert joined.status_code == 400
    from core.models import User

    assert not User.objects.filter(email__in=["new@example.com", "someone.else@example.com"])


def test_new_person_sets_name_and_password_and_is_in() -> None:
    from core.models import User

    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com", role="manager")
    mail.outbox.clear()
    client = Client()
    response = call(
        client,
        "POST",
        "/invitations/join",
        _link_body(link, full_name="  Ọlá   Adé ", password="correct horse battery staple 42"),
    )
    assert response.status_code == 200, response.content
    assert response.json()["id"] == business["id"]
    assert response.json()["role"] == "manager"

    user = User.objects.get(email="new@example.com")
    assert user.full_name == "Ọlá Adé"
    assert user.email_verified
    assert user.check_password("correct horse battery staple 42")
    # Signed in straight away, inside the business; no confirmation email.
    assert call(client, "GET", f"/b/{business['id']}").status_code == 200
    assert mail.outbox == []
    # They can sign in again later with the password they chose.
    login = Client().post(
        "/api/auth/login",
        {"email": "new@example.com", "password": "correct horse battery staple 42"},
        content_type="application/json",
    )
    assert login.status_code == 200
    with tenancy.scope(business_id=business["id"]):
        assert AuditEvent.objects.filter(
            business_id=business["id"], action="invitation.accepted", actor_id=user.pk
        ).exists()


def test_join_link_works_once() -> None:
    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com")
    body = _link_body(link, full_name="New", password="correct horse battery staple 42")
    assert call(Client(), "POST", "/invitations/join", body).status_code == 200
    again = call(Client(), "POST", "/invitations/join", body)
    assert again.status_code == 400


def test_join_refuses_an_address_that_already_has_an_account() -> None:
    """A link must never set the password of an existing account."""
    _, owner_client, business = owner_with_business()
    existing = make_user("taken@example.com")
    link = _invite(owner_client, business["id"], "taken@example.com")
    response = call(
        Client(),
        "POST",
        "/invitations/join",
        _link_body(link, full_name="Mallory", password="another strong passphrase 99"),
    )
    assert response.status_code == 409
    existing.refresh_from_db()
    assert existing.check_password("correct horse battery staple 42")
    assert existing.full_name == "Ada Owner"


@pytest.mark.parametrize(
    ("full_name", "password"),
    [
        ("New Person", "short"),
        ("New Person", "new@example.com"),
        ("", "correct horse battery staple 42"),
        ("Bad\x07Name", "correct horse battery staple 42"),
    ],
)
def test_join_checks_name_and_password(full_name: str, password: str) -> None:
    from core.models import User

    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com")
    response = call(
        Client(),
        "POST",
        "/invitations/join",
        _link_body(link, full_name=full_name, password=password),
    )
    assert response.status_code in {400, 422}
    assert not User.objects.filter(email="new@example.com").exists()
    # The invitation is still usable after a failed attempt.
    ok = call(
        Client(),
        "POST",
        "/invitations/join",
        _link_body(link, full_name="New", password="correct horse battery staple 42"),
    )
    assert ok.status_code == 200


def test_join_needs_a_csrf_token() -> None:
    _, owner_client, business = owner_with_business()
    link = _invite(owner_client, business["id"], "new@example.com")
    response = Client(enforce_csrf_checks=True).post(
        "/api/invitations/join",
        _link_body(link, full_name="New", password="correct horse battery staple 42"),
        content_type="application/json",
    )
    assert response.status_code == 403


def test_inviter_is_told_when_the_email_did_not_go_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.accounts import emails

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise OSError("provider said no")

    _, owner_client, business = owner_with_business()
    ok = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "a@example.com", "role": "viewer"},
    )
    assert ok.json()["email_sent"] is True
    monkeypatch.setattr(emails, "deliver", refuse)
    failed = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "b@example.com", "role": "viewer"},
    )
    assert failed.status_code == 201
    assert failed.json()["email_sent"] is False
    resent = call(
        owner_client, "POST", f"/b/{business['id']}/invitations/{failed.json()['id']}/resend"
    )
    assert resent.json()["email_sent"] is False


def test_invitee_sees_and_accepts_invitation_in_app_without_the_email() -> None:
    _, owner_client, business = owner_with_business()
    call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "inapp@example.com", "role": "manager"},
    )
    client = signed_in_client(make_user("inapp@example.com"))
    mine = call(client, "GET", "/invitations").json()
    assert [(i["business_name"], i["role"]) for i in mine] == [("Acme Ltd", "manager")]
    joined = call(client, "POST", f"/invitations/{mine[0]['id']}/accept")
    assert joined.status_code == 200
    assert joined.json()["role"] == "manager"
    assert call(client, "GET", "/invitations").json() == []


def test_invitee_cannot_accept_someone_elses_invitation_by_id() -> None:
    _, owner_client, business = owner_with_business()
    call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "invited@example.com", "role": "owner"},
    )
    with tenancy.scope(business_id=business["id"]):
        inv_id = Invitation.objects.get().id
    stranger = signed_in_client(make_user("stranger@example.com"))
    assert call(stranger, "GET", "/invitations").json() == []
    assert call(stranger, "POST", f"/invitations/{inv_id}/accept").status_code == 400
    assert call(stranger, "POST", f"/invitations/{inv_id}/decline").status_code == 400


def test_decline_invitation() -> None:
    _, owner_client, business = owner_with_business()
    call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "no@example.com", "role": "viewer"},
    )
    client = signed_in_client(make_user("no@example.com"))
    inv = call(client, "GET", "/invitations").json()[0]
    assert call(client, "POST", f"/invitations/{inv['id']}/decline").status_code == 200
    assert call(client, "POST", f"/invitations/{inv['id']}/accept").status_code == 400


def test_invitations_expire() -> None:
    _, owner_client, business = owner_with_business()
    link = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "slow@example.com", "role": "viewer"},
    ).json()["invite_link"]
    with tenancy.scope(business_id=business["id"]):
        Invitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    client = signed_in_client(make_user("slow@example.com"))
    assert call(client, "GET", "/invitations").json() == []
    token = link_part(link)
    assert call(client, "POST", "/invitations/accept", {"token": token}).status_code == 400
    listed = call(owner_client, "GET", f"/b/{business['id']}/members").json()["invitations"]
    assert listed[0]["expired"] is True


def test_resend_replaces_the_link_and_revoke_kills_it() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    first = call(
        owner_client, "POST", f"/b/{bid}/invitations", {"email": "r@example.com", "role": "viewer"}
    ).json()
    second = call(owner_client, "POST", f"/b/{bid}/invitations/{first['id']}/resend").json()
    assert second["invite_link"] != first["invite_link"]
    client = signed_in_client(make_user("r@example.com"))
    old = link_part(first["invite_link"])
    assert call(client, "POST", "/invitations/accept", {"token": old}).status_code == 400

    assert call(owner_client, "DELETE", f"/b/{bid}/invitations/{first['id']}").status_code == 204
    new = link_part(second["invite_link"])
    assert call(client, "POST", "/invitations/accept", {"token": new}).status_code == 400


def test_reinviting_replaces_the_open_invitation() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    for role in ("viewer", "analyst"):
        assert (
            call(
                owner_client,
                "POST",
                f"/b/{bid}/invitations",
                {"email": "twice@example.com", "role": role},
            ).status_code
            == 201
        )
    pending = call(owner_client, "GET", f"/b/{bid}/members").json()["invitations"]
    assert [(i["email"], i["role"]) for i in pending] == [("twice@example.com", "analyst")]


def test_cannot_invite_existing_member() -> None:
    _, owner_client, business = owner_with_business()
    response = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "owner@example.com", "role": "viewer"},
    )
    assert response.status_code == 400


# --- Audit log -------------------------------------------------------------------


def test_membership_changes_are_audited() -> None:
    _, owner_client, business = owner_with_business()
    bid = business["id"]
    invite_and_join(owner_client, bid, "a@example.com", "viewer")
    actions = [e["action"] for e in call(owner_client, "GET", f"/b/{bid}/audit").json()]
    assert actions == [
        "invitation.accepted",
        "invitation.created",
        "business.profile_updated",
        "business.created",
    ]


def test_sign_in_is_audited_for_the_account() -> None:
    from core.tests.auth_helpers import PASSWORD, post

    user = make_user("audit@example.com")
    from django.test import Client

    client = Client()
    assert post(client, "/login", {"email": user.email, "password": PASSWORD}).status_code == 200
    with tenancy.scope(user_id=user.pk):
        assert list(AuditEvent.objects.values_list("action", flat=True)) == ["auth.login"]


# --- Abuse protection ------------------------------------------------------------


def test_workspace_writes_need_a_csrf_token() -> None:
    from django.test import Client

    _, _, business = owner_with_business()
    user = make_user("csrf@example.com")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    response = client.post(
        "/api/businesses",
        {"name": "X", "currency": "NGN", "timezone": "UTC"},
        content_type="application/json",
    )
    assert response.status_code == 403
    owner_client = Client(enforce_csrf_checks=True)
    from core.models import User

    owner_client.force_login(User.objects.get(email="owner@example.com"))
    patched = owner_client.patch(
        f"/api/b/{business['id']}", {"name": "Y"}, content_type="application/json"
    )
    assert patched.status_code == 403


def test_invitations_are_rate_limited() -> None:
    from core.accounts import ratelimit

    _, owner_client, business = owner_with_business()
    for i in range(ratelimit.INVITES_PER_BUSINESS.limit):
        response = call(
            owner_client,
            "POST",
            f"/b/{business['id']}/invitations",
            {"email": f"p{i}@example.com", "role": "viewer"},
        )
        assert response.status_code == 201
    response = call(
        owner_client,
        "POST",
        f"/b/{business['id']}/invitations",
        {"email": "one-more@example.com", "role": "viewer"},
    )
    assert response.status_code == 429
