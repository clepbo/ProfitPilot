"""Cross-tenant guarantee (PRD AC11): with two businesses, nothing of one is
reachable from the other. Every workspace endpoint is found automatically
from the API schema, so a new endpoint is covered the moment it exists."""

from __future__ import annotations

import re
from typing import Any

import pytest

from config.api import api
from core.models import Invitation
from core.tests.processing_helpers import make_run
from core.tests.workspace_helpers import call, invite_and_join, owner_with_business
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db

# Endpoints that are not under /b/{business_id}. A new one must be added
# here on purpose, after checking it cannot reach another business's data.
NON_WORKSPACE = {
    "/api/health",
    "/api/health/ready",
    "/api/businesses",
    "/api/onboarding",
    "/api/invitations",
    # Need the secret link token and the invited address; tested in test_workspaces.
    "/api/invitations/preview",
    "/api/invitations/join",
    "/api/invitations/accept",
    "/api/invitations/{invitation_id}/accept",
    "/api/invitations/{invitation_id}/decline",
}

# Valid values for every body field any endpoint takes, so requests reach
# the access check instead of failing validation.
BODY = {
    "name": "Hijacked",
    "currency": "USD",
    "timezone": "UTC",
    "email": "attacker-friend@example.com",
    "role": "owner",
    "token": "x",
    "size": 10,
    "sheets": [],
    "exclude_error_rows": True,
    "industry": "retail",
    "answers": {},
    "changes": [],
}


def _workspace_operations() -> list[tuple[str, str]]:
    schema = api.get_openapi_schema()
    ops = []
    for path, methods in schema["paths"].items():
        if path.startswith("/api/auth/"):
            continue
        if "{business_id}" not in path:
            assert path in NON_WORKSPACE, f"{path} is not a workspace endpoint; review it"
            continue
        ops += [(path, m.upper()) for m in methods]
    return ops


def _fill(path: str, ids: dict[str, Any]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(ids[m.group(1)]), path).removeprefix("/api")


def test_every_workspace_endpoint_is_found() -> None:
    ops = _workspace_operations()
    assert ("/api/b/{business_id}/members", "GET") in ops
    assert len(ops) >= 9


@pytest.fixture
def two_businesses() -> dict[str, Any]:
    _, a_client, a = owner_with_business("a-owner@example.com", "Alpha")
    invite_and_join(a_client, a["id"], "a-viewer@example.com", "viewer")
    call(
        a_client,
        "POST",
        f"/b/{a['id']}/invitations",
        {"email": "pending@example.com", "role": "viewer"},
    )
    _, b_client, b = owner_with_business("b-owner@example.com", "Bravo")
    with tenancy.scope(business_id=a["id"]):
        a_invitation = Invitation.objects.filter(accepted_at__isnull=True).get().id
    a_member = call(a_client, "GET", f"/b/{a['id']}/members").json()["members"][1]["id"]
    a_upload = call(a_client, "POST", f"/b/{a['id']}/uploads").json()["id"]
    a_file = call(
        a_client, "POST", f"/b/{a['id']}/uploads/{a_upload}/files", {"name": "a.csv", "size": 10}
    ).json()["file"]["id"]
    a_run = make_run(a["id"]).id
    return {
        "a_run": a_run,
        "a_upload": a_upload,
        "a_file": a_file,
        "a": a,
        "b": b,
        "a_client": a_client,
        "b_client": b_client,
        "a_member": a_member,
        "a_invitation": a_invitation,
    }


def test_outsider_gets_404_on_every_workspace_endpoint(two_businesses: dict[str, Any]) -> None:
    t = two_businesses
    ids = {
        "business_id": t["a"]["id"],
        "member_id": t["a_member"],
        "invitation_id": t["a_invitation"],
        "upload_id": t["a_upload"],
        "file_id": t["a_file"],
        "run_id": t["a_run"],
    }
    for path, method in _workspace_operations():
        response = call(t["b_client"], method, _fill(path, ids), BODY)
        assert response.status_code == 404, f"{method} {path}: {response.status_code}"


def test_own_business_cannot_reach_other_businesses_objects(
    two_businesses: dict[str, Any],
) -> None:
    """B's owner uses B's id in the URL but A's member and invitation ids."""
    t = two_businesses
    ids = {
        "business_id": t["b"]["id"],
        "member_id": t["a_member"],
        "invitation_id": t["a_invitation"],
        "upload_id": t["a_upload"],
        "file_id": t["a_file"],
        "run_id": t["a_run"],
    }
    for path, method in _workspace_operations():
        if not any(
            f"{{{k}}}" in path for k in ("member_id", "invitation_id", "upload_id", "run_id")
        ):
            continue
        response = call(t["b_client"], method, _fill(path, ids), BODY)
        assert response.status_code == 404, f"{method} {path}: {response.status_code}"


def test_other_business_data_is_unchanged_and_unlisted(two_businesses: dict[str, Any]) -> None:
    t = two_businesses
    test_outsider_gets_404_on_every_workspace_endpoint(t)
    a_view = call(t["a_client"], "GET", f"/b/{t['a']['id']}/members").json()
    assert {m["email"] for m in a_view["members"]} == {
        "a-owner@example.com",
        "a-viewer@example.com",
    }
    assert [i["email"] for i in a_view["invitations"]] == ["pending@example.com"]
    assert call(t["a_client"], "GET", f"/b/{t['a']['id']}").json()["name"] == "Alpha"
    assert [b["name"] for b in call(t["b_client"], "GET", "/businesses").json()] == ["Bravo"]
    b_audit = call(t["b_client"], "GET", f"/b/{t['b']['id']}/audit").json()
    assert [e["action"] for e in b_audit] == ["business.profile_updated", "business.created"]
    a_uploads = call(t["a_client"], "GET", f"/b/{t['a']['id']}/uploads").json()["uploads"]
    assert sorted(len(u["files"]) for u in a_uploads) == [0, 1]
    assert call(t["b_client"], "GET", f"/b/{t['b']['id']}/uploads").json()["uploads"] == []


def test_random_business_id_is_404() -> None:
    _, client, _ = owner_with_business()
    response = call(client, "GET", "/b/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert call(client, "GET", "/b/not-a-uuid").status_code in {404, 422}
