"""Database-level tenant isolation (layer 2). These run as a restricted role
(see conftest.py), like the app in production."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction

from core.models import AuditEvent, Business, Membership, Role, TenantContextMissing, TenantModel
from core.tests.auth_helpers import make_user
from core.workspaces import tenancy

pytestmark = pytest.mark.django_db


def _sql(query: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(query, params or [])
        return list(cursor.fetchall()) if cursor.description else []


def _business(name: str) -> tuple[Business, uuid.UUID]:
    user = make_user(f"{name.lower()}@example.com")
    bid = uuid.uuid4()
    with tenancy.scope(business_id=bid, user_id=user.pk):
        business = Business.objects.create(
            id=bid, name=name, currency="NGN", timezone="UTC", created_by_id=user.pk
        )
        Membership.objects.create(business=business, user=user, role=Role.OWNER)
    return business, user.pk


def test_tests_run_as_a_role_that_cannot_bypass_rls() -> None:
    ((privileged,),) = _sql(
        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
    )
    assert privileged is False


def _tenant_tables() -> set[str]:
    tables = {
        m._meta.db_table
        for m in apps.get_models()
        if issubclass(m, TenantModel) and not m._meta.abstract
    }
    return tables | {Business._meta.db_table, AuditEvent._meta.db_table}


def test_every_tenant_table_has_forced_rls_and_a_policy() -> None:
    for table in sorted(_tenant_tables()):
        ((enabled, forced),) = _sql(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
            [table],
        )
        ((policies,),) = _sql("SELECT count(*) FROM pg_policies WHERE tablename = %s", [table])
        assert enabled and forced, f"{table}: row-level security is not enabled and forced"
        assert policies >= 1, f"{table}: no RLS policy"


def test_without_context_tenant_tables_look_empty() -> None:
    _business("Alpha")
    assert _sql("SELECT count(*) FROM core_business") == [(0,)]
    assert _sql("SELECT count(*) FROM core_membership") == [(0,)]
    assert _sql("SELECT count(*) FROM core_invitation") == [(0,)]


def test_raw_sql_sees_only_the_active_business() -> None:
    a, _ = _business("Alpha")
    b, _ = _business("Bravo")
    with tenancy.scope(business_id=a.id):
        # Even an unfiltered raw query returns only Alpha's rows.
        assert _sql("SELECT name FROM core_business") == [("Alpha",)]
        assert _sql("SELECT DISTINCT business_id FROM core_membership") == [(a.id,)]
        assert _sql("UPDATE core_business SET name = 'x' WHERE id = %s", [b.id]) == []
        assert _sql("DELETE FROM core_membership WHERE business_id = %s", [b.id]) == []
    with tenancy.scope(business_id=b.id):
        assert _sql("SELECT name FROM core_business") == [("Bravo",)]
        assert _sql("SELECT count(*) FROM core_membership") == [(1,)]


def test_cannot_write_rows_into_another_business() -> None:
    a, _ = _business("Alpha")
    b, _ = _business("Bravo")
    intruder = make_user("intruder@example.com")
    with tenancy.scope(business_id=a.id), pytest.raises(DatabaseError), transaction.atomic():
        _sql(
            "INSERT INTO core_membership (business_id, user_id, role, created_at)"
            " VALUES (%s, %s, 'owner', now())",
            [b.id, intruder.pk],
        )


def test_user_context_shows_only_own_memberships() -> None:
    a, a_owner = _business("Alpha")
    _business("Bravo")
    with tenancy.scope(user_id=a_owner):
        assert _sql("SELECT business_id FROM core_membership") == [(a.id,)]
        assert _sql("SELECT name FROM core_business") == [("Alpha",)]


def test_audit_log_is_append_only() -> None:
    a, owner = _business("Alpha")
    with tenancy.scope(business_id=a.id, user_id=owner):
        AuditEvent.objects.create(business_id=a.id, actor_id=owner, action="test.event")
        assert AuditEvent.objects.filter(business_id=a.id).update(action="changed") == 0
        assert _sql("DELETE FROM core_auditevent") == []
        assert list(AuditEvent.objects.values_list("action", flat=True)) == ["test.event"]


def test_tenant_manager_refuses_to_query_without_business() -> None:
    with pytest.raises(TenantContextMissing):
        list(Membership.objects.all())


def test_scope_restores_the_outer_context() -> None:
    a, _ = _business("Alpha")
    b, _ = _business("Bravo")
    with tenancy.scope(business_id=a.id):
        with tenancy.scope(business_id=b.id):
            assert tenancy.current_business_id() == b.id
            assert _sql("SELECT name FROM core_business") == [("Bravo",)]
        assert tenancy.current_business_id() == a.id
        assert _sql("SELECT name FROM core_business") == [("Alpha",)]
    assert tenancy.current_business_id() is None
    assert _sql("SELECT current_setting('app.business_id', true)") in ([("",)], [(None,)])


def test_scope_is_cleared_after_an_error() -> None:
    a, _ = _business("Alpha")
    with pytest.raises(RuntimeError), tenancy.scope(business_id=a.id):
        raise RuntimeError("boom")
    assert tenancy.current_business_id() is None
    assert _sql("SELECT count(*) FROM core_business") == [(0,)]
