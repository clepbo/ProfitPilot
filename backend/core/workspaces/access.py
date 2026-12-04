"""Workspace endpoints: the business comes from the URL, and membership and
role are checked on every request before the view runs.

    @router.get("/b/{business_id}/things", auth=verified_user)
    @workspace(Perm.VIEW_REPORTS)
    def things(request, business_id: uuid.UUID): ...

The view runs inside tenancy.scope() for that business, so tenant queries
are filtered in code and by Postgres RLS. Views must return plain data
(schemas, dicts), not lazy querysets, because the scope ends when they
return.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable
from typing import Any, TypeVar, cast

from django.http import HttpRequest
from ninja.errors import HttpError

from core.models import Membership, User
from core.workspaces import tenancy
from core.workspaces.permissions import Perm, allows

F = TypeVar("F", bound=Callable[..., Any])

# Same answer whether the business does not exist or the user is not a
# member, so IDs of other businesses cannot be probed.
NOT_FOUND = "Business not found."
FORBIDDEN = "Your role in this business does not allow this."


def current_membership(request: HttpRequest) -> Membership:
    return cast(Membership, request.membership)  # type: ignore[attr-defined]


def workspace(perm: Perm) -> Callable[[F], F]:
    def decorator(view: F) -> F:
        @functools.wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            user: User = request.auth  # type: ignore[attr-defined]
            business_id = kwargs.get("business_id")
            if not isinstance(business_id, uuid.UUID):
                raise HttpError(404, NOT_FOUND)
            with tenancy.scope(business_id=business_id, user_id=user.pk, user_email=user.email):
                membership = (
                    Membership.objects.select_related("business", "user").filter(user=user).first()
                )
                if membership is None:
                    raise HttpError(404, NOT_FOUND)
                if not allows(membership.role, perm):
                    raise HttpError(403, FORBIDDEN)
                request.membership = membership  # type: ignore[attr-defined]
                return view(request, *args, **kwargs)

        return cast(F, wrapper)

    return decorator
