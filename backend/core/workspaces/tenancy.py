"""The active business for this request or task.

Two things are set together and only inside a database transaction:

* a context variable that TenantManager reads, so ORM queries on tenant
  tables are filtered by business in code, and
* the Postgres settings `app.business_id`, `app.user_id` and `app.user_email`
  (transaction-local, `set_config(..., true)`), which the row-level security
  policies read. Transaction-local matters: Neon's pooled endpoint is
  PgBouncer in transaction mode, so a session-level setting could leak to
  another client's queries.

Both are cleared when the block ends, even on error.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar

from django.db import connection, transaction

_business: ContextVar[uuid.UUID | None] = ContextVar("business_id", default=None)


def current_business_id() -> uuid.UUID | None:
    return _business.get()


def _set_db(business_id: uuid.UUID | None, user_id: uuid.UUID | None, email: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.business_id', %s, true),"
            " set_config('app.user_id', %s, true),"
            " set_config('app.user_email', %s, true)",
            [
                str(business_id) if business_id else "",
                str(user_id) if user_id else "",
                email.lower(),
            ],
        )


@contextmanager
def scope(
    *,
    business_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    user_email: str = "",
) -> Iterator[None]:
    """Run the block in one transaction with this tenant context.

    `business_id` unlocks that business's rows. `user_id` and `user_email`
    (without a business) let a user see their own memberships and the
    invitations addressed to them, which the switcher and invitation
    acceptance need. Nested scopes restore the outer context on exit."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('app.business_id', true),"
                " current_setting('app.user_id', true),"
                " current_setting('app.user_email', true)"
            )
            row = cursor.fetchone()
        saved = [value or "" for value in (row or ("", "", ""))]
        token = _business.set(business_id)
        try:
            _set_db(business_id, user_id, user_email)
            yield
            # On error the transaction (or savepoint) rolls back, and the
            # settings with it. On success, put back the outer context.
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('app.business_id', %s, true),"
                    " set_config('app.user_id', %s, true),"
                    " set_config('app.user_email', %s, true)",
                    saved,
                )
        finally:
            _business.reset(token)


def business_scope(
    business_id: uuid.UUID, user_id: uuid.UUID | None = None
) -> AbstractContextManager[None]:
    """Shorthand for background tasks working on one business."""
    return scope(business_id=business_id, user_id=user_id)
