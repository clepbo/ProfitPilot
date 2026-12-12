from __future__ import annotations

import uuid
import zoneinfo
from datetime import datetime
from functools import lru_cache
from typing import Any

from ninja import Schema
from pydantic import Field, field_validator

from core.accounts.schemas import _CONTROL, PASSWORD_MAX, _clean_email
from core.models import Role
from core.workspaces.currencies import CURRENCIES

ROLE_VALUES = {r.value for r in Role}


@lru_cache(maxsize=1)
def _timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def _clean_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("Enter a name.")
    if _CONTROL.search(value):
        raise ValueError("Name contains invalid characters.")
    return value


def _clean_currency(value: str) -> str:
    value = value.strip().upper()
    if value not in CURRENCIES:
        raise ValueError("Choose a valid currency code, such as NGN, GBP or USD.")
    return value


def _clean_timezone(value: str) -> str:
    value = value.strip()
    if value not in _timezones():
        raise ValueError("Choose a valid time zone, such as Africa/Lagos.")
    return value


def _clean_role(value: str) -> str:
    if value not in ROLE_VALUES:
        raise ValueError("Choose a role: owner, manager, analyst or viewer.")
    return value


class BusinessIn(Schema):
    name: str = Field(max_length=120)
    currency: str = Field(max_length=3)
    timezone: str = Field(max_length=64)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _clean_name(v)

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str) -> str:
        return _clean_currency(v)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str) -> str:
        return _clean_timezone(v)


class BusinessPatch(Schema):
    name: str | None = Field(default=None, max_length=120)
    currency: str | None = Field(default=None, max_length=3)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _clean_name(v)

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        return None if v is None else _clean_currency(v)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str | None) -> str | None:
        return None if v is None else _clean_timezone(v)


class BusinessOut(Schema):
    id: uuid.UUID
    name: str
    currency: str
    timezone: str
    role: str
    permissions: list[str]
    # What kind of business it is ("" until set) and whether the owner has
    # finished (or skipped) the setup questions.
    industry: str = ""
    onboarded: bool = False


# --- Business profile (onboarding) --------------------------------------------


class OptionOut(Schema):
    value: str
    label: str


class QuestionOut(Schema):
    key: str
    label: str
    help: str
    type: str
    options: list[OptionOut]
    ask_at: str
    required: bool


class IndustryOut(Schema):
    key: str
    label: str
    description: str
    icon: str
    terms: dict[str, str]
    questions: list[QuestionOut]


class OnboardingOut(Schema):
    industries: list[IndustryOut]


class ProfileOut(Schema):
    industry: str
    industry_label: str
    # The module that reads new uploads, e.g. "restaurant" or "general".
    module_key: str
    answers: dict[str, Any]
    terms: dict[str, str]
    onboarded: bool
    questions: list[QuestionOut]


class ProfileIn(Schema):
    industry: str = Field(max_length=32)
    # Answers keyed by question key. Checked against the industry's
    # questions in core.profiles.clean_answers.
    answers: dict[str, Any] = Field(default_factory=dict, max_length=40)
    # True when the owner finishes (or skips) the setup questions.
    complete: bool = True


class MemberOut(Schema):
    id: int
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    joined_at: datetime
    is_you: bool


class InvitationOut(Schema):
    id: int
    email: str
    role: str
    created_at: datetime
    expires_at: datetime
    expired: bool


class InvitationCreated(InvitationOut):
    # The accept link, returned once so the inviter can share it directly
    # (useful while outgoing email is limited). Only the invited address can
    # accept it, so it gives the inviter no extra power.
    invite_link: str
    # False when the email could not be handed to the provider, so the
    # inviter knows to send the link themselves.
    email_sent: bool


class MembersOut(Schema):
    members: list[MemberOut]
    invitations: list[InvitationOut]


class InviteIn(Schema):
    email: str = Field(max_length=254)
    role: str = Field(max_length=16)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _clean_email(v)

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        return _clean_role(v)


class RoleIn(Schema):
    role: str = Field(max_length=16)

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        return _clean_role(v)


class MyInvitationOut(Schema):
    id: int
    business_id: uuid.UUID
    business_name: str
    role: str
    expires_at: datetime


class AcceptTokenIn(Schema):
    token: str = Field(min_length=1, max_length=128)


class InviteLinkIn(AcceptTokenIn):
    """The token and the invited address, both from the link's #fragment."""

    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _clean_email(v)


class InvitePreviewOut(Schema):
    email: str
    business_name: str
    inviter_name: str
    role: str
    # Whether to show "set up your account" or "sign in to accept". Only a
    # holder of a valid link for this address can learn it.
    has_account: bool


class JoinIn(InviteLinkIn):
    full_name: str = Field(max_length=150)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _clean_name(v)


class AuditEventOut(Schema):
    id: int
    action: str
    actor_id: uuid.UUID | None
    actor_name: str
    target: str
    data: dict[str, Any]
    at: datetime
