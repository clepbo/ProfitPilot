"""Append-only audit log (AuditEvent). Postgres refuses UPDATE and DELETE on
the table for the app role, so recorded events cannot be altered.

Call `record` inside a tenancy scope: business events need the business
active; account events (sign-in) need the user id set."""

from __future__ import annotations

import uuid
from typing import Any

from core.models import AuditEvent


class Action:
    LOGIN = "auth.login"
    LOGOUT = "auth.logout"
    BUSINESS_CREATED = "business.created"
    BUSINESS_UPDATED = "business.updated"
    PROFILE_UPDATED = "business.profile_updated"
    INVITATION_CREATED = "invitation.created"
    INVITATION_RESENT = "invitation.resent"
    INVITATION_REVOKED = "invitation.revoked"
    INVITATION_ACCEPTED = "invitation.accepted"
    INVITATION_DECLINED = "invitation.declined"
    MEMBER_ROLE_CHANGED = "membership.role_changed"
    MEMBER_REMOVED = "membership.removed"
    MEMBER_LEFT = "membership.left"


def record(
    action: str,
    *,
    actor_id: uuid.UUID | None,
    business_id: uuid.UUID | None = None,
    target: str = "",
    data: dict[str, Any] | None = None,
) -> None:
    AuditEvent.objects.create(
        action=action,
        actor_id=actor_id,
        business_id=business_id,
        target=target,
        data=data or {},
    )
