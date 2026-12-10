"""Business profile: industry and setup questions (onboarding)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from core import profiles
from core.models import DataUpload
from core.tests.auth_helpers import make_user, signed_in_client
from core.tests.workspace_helpers import call, create_business, invite_and_join
from core.workspaces import tenancy
from modules import base

pytestmark = pytest.mark.django_db


def _new_owner(industry: str | None = None) -> tuple[Any, dict[str, Any]]:
    client = signed_in_client(make_user("owner@example.com"))
    return client, create_business(client, industry=industry)


def _put(client: Any, bid: str, body: dict[str, Any]) -> Any:
    return call(client, "PUT", f"/b/{bid}/profile", body)


# --- Catalogue ---------------------------------------------------------------------


def test_onboarding_lists_industries_with_their_words_and_questions() -> None:
    client, _ = _new_owner()
    data = call(client, "GET", "/onboarding").json()
    keys = [i["key"] for i in data["industries"]]
    assert keys[0] == "restaurant"
    assert {"retail", "wholesale", "services", "hospitality", "manufacturing"} <= set(keys)
    assert keys[-1] == "other"
    restaurant = data["industries"][0]
    assert restaurant["terms"]["items"] == "menu items"
    assert restaurant["terms"]["locations"] == "outlets"
    questions = {q["key"]: q for q in restaurant["questions"]}
    assert [q["key"] for q in restaurant["questions"][:3]] == [
        "locations",
        "channels",
        "cost_types",
    ]
    # The restaurant words its options for restaurants.
    assert {"value": "in_person", "label": "Dine-in"} in questions["channels"]["options"]
    assert questions["locations"]["label"] == "How many outlets do you run?"
    assert restaurant["icon"] == "food"
    retail = next(i for i in data["industries"] if i["key"] == "retail")
    assert retail["terms"]["locations"] == "shops"


def test_onboarding_needs_sign_in() -> None:
    from django.test import Client

    assert Client().get("/api/onboarding").status_code in (401, 403)


# --- Setting the profile -----------------------------------------------------------


def test_new_business_starts_without_a_profile_and_uses_the_general_module() -> None:
    client, biz = _new_owner()
    assert biz["industry"] == ""
    assert biz["onboarded"] is False
    profile = call(client, "GET", f"/b/{biz['id']}/profile").json()
    assert profile["module_key"] == "general"
    assert profile["answers"]["locations"] == "one"
    assert profile["onboarded"] is False
    upload = call(client, "POST", f"/b/{biz['id']}/uploads").json()
    assert upload["module_key"] == "general"


def test_owner_sets_industry_and_answers() -> None:
    client, biz = _new_owner()
    response = _put(
        client,
        biz["id"],
        {
            "industry": "retail",
            "answers": {
                "locations": "few",
                "channels": ["online", "in_person", "online"],
                "cost_types": ["rent", "stock"],
            },
        },
    )
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["industry"] == "retail"
    assert data["industry_label"] == "Shop or retail"
    assert data["module_key"] == "general"
    assert data["onboarded"] is True
    # De-duplicated, in the order the options are listed.
    assert data["answers"]["channels"] == ["in_person", "online"]
    assert data["answers"]["cost_types"] == ["stock", "rent"]
    assert data["terms"]["location"] == "shop"
    me = call(client, "GET", f"/b/{biz['id']}").json()
    assert me["industry"] == "retail" and me["onboarded"] is True


def test_restaurant_uploads_use_the_restaurant_module_and_keep_it() -> None:
    client, biz = _new_owner()
    assert _put(client, biz["id"], {"industry": "restaurant"}).status_code == 200
    first = call(client, "POST", f"/b/{biz['id']}/uploads").json()
    assert first["module_key"] == "restaurant"
    # Changing industry later doesn't change how earlier uploads are read.
    assert _put(client, biz["id"], {"industry": "services"}).status_code == 200
    second = call(client, "POST", f"/b/{biz['id']}/uploads").json()
    assert second["module_key"] == "general"
    with tenancy.scope(business_id=biz["id"]):
        assert DataUpload.objects.get(id=first["id"]).module_key == "restaurant"


def test_skipping_still_finishes_onboarding_with_defaults() -> None:
    client, biz = _new_owner()
    data = _put(client, biz["id"], {"industry": "other", "answers": {}}).json()
    assert data["onboarded"] is True
    assert data["answers"]["channels"] == ["in_person"]
    assert data["answers"]["cost_types"] == []


def test_answers_can_be_saved_step_by_step() -> None:
    client, biz = _new_owner()
    _put(client, biz["id"], {"industry": "wholesale", "complete": False})
    _put(
        client,
        biz["id"],
        {"industry": "wholesale", "answers": {"locations": "many"}, "complete": False},
    )
    data = _put(
        client, biz["id"], {"industry": "wholesale", "answers": {"channels": ["b2b"]}}
    ).json()
    assert data["answers"]["locations"] == "many"
    assert data["answers"]["channels"] == ["b2b"]
    assert data["onboarded"] is True


def test_something_else_keeps_a_short_note() -> None:
    client, biz = _new_owner()
    data = _put(
        client,
        biz["id"],
        {"industry": "other", "answers": {"industry_note": "  Solar   panel installs "}},
    ).json()
    assert data["answers"]["industry_note"] == "Solar panel installs"
    too_long = _put(
        client, biz["id"], {"industry": "other", "answers": {"industry_note": "x" * 81}}
    )
    assert too_long.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"industry": "casino"},
        {"industry": ""},
        {"industry": "retail", "answers": {"locations": "dozens"}},
        {"industry": "retail", "answers": {"channels": "online"}},
        {"industry": "retail", "answers": {"channels": ["telepathy"]}},
        {"industry": "retail", "answers": {"channels": ["online"] * 5000}},
        {"industry": "retail", "answers": {"channels": [["online"]]}},
        {"industry": "retail", "answers": {"is_admin": True}},
        {"industry": "other", "answers": {"industry_note": "bad\x00text"}},
    ],
)
def test_bad_answers_are_refused(body: dict[str, Any]) -> None:
    client, biz = _new_owner()
    response = _put(client, biz["id"], body)
    assert response.status_code == 422, response.content
    assert call(client, "GET", f"/b/{biz['id']}/profile").json()["industry"] == ""


def test_profile_change_is_audited() -> None:
    client, biz = _new_owner()
    _put(client, biz["id"], {"industry": "retail", "answers": {"locations": "few"}})
    events = call(client, "GET", f"/b/{biz['id']}/audit").json()
    assert events[0]["action"] == "business.profile_updated"


@pytest.mark.parametrize("role", ["manager", "analyst", "viewer"])
def test_only_owners_change_the_profile(role: str) -> None:
    owner, biz = _new_owner("retail")
    _, member = invite_and_join(owner, biz["id"], f"{role}@example.com", role)
    assert call(member, "GET", f"/b/{biz['id']}/profile").status_code == 200
    assert _put(member, biz["id"], {"industry": "services"}).status_code == 403


# --- How answers change the way data is read -----------------------------------------


def test_one_location_means_no_location_column_is_needed() -> None:
    restaurant = base.get("restaurant")
    one = profiles.profiled("restaurant", "restaurant", {"locations": "one"})
    few = profiles.profiled("restaurant", "restaurant", {"locations": "few"})

    def outlet(module: base.IndustryModule) -> base.FieldSpec:
        orders = next(t for t in module.dataset_tables() if t.key == "orders")
        spec = orders.get_field("outlet_id")
        assert spec is not None
        return spec

    assert outlet(restaurant).required is True
    assert outlet(few).required is True
    assert outlet(one).required is False
    assert "one location" in outlet(one).blank_note
    # It is still the restaurant module for everything else.
    assert one.key == "restaurant" and one.version == restaurant.version
    assert isinstance(one, base.IndustryModule)


def test_stale_answers_fall_back_to_defaults() -> None:
    answers = profiles.profile_answers(
        "retail", {"locations": "galaxy", "channels": ["online", "fax"], "cost_types": ["staff"]}
    )
    assert answers["locations"] == "one"
    assert answers["channels"] == ["in_person"]
    assert answers["cost_types"] == ["staff"]


def test_unknown_industry_reads_data_with_the_general_module() -> None:
    assert base.module_for_industry("").key == "general"
    assert base.module_for_industry("spaceport").key == "general"
    assert base.module_for_industry("restaurant").key == "restaurant"


def test_ai_matching_is_told_what_kind_of_business_it_is() -> None:
    from core.validation import ai_match

    module = profiles.profiled(
        "general",
        "services",
        {"locations": "few", "channels": ["delivery"], "industry_note": "Mobile mechanics"},
    )
    payload = json.loads(ai_match._payload(module, [], []))
    assert payload["business"] == {
        "industry": "Services",
        "described_as": "Mobile mechanics",
        "locations": ["2 to 5"],
        "sells_through": ["At the customer's place"],
        "main_costs": [],
    }
    assert "business" not in json.loads(ai_match._payload(base.get("general"), [], []))
