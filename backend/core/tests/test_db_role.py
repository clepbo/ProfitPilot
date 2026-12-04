import pytest
from django.core.management import CommandError, call_command
from django.db import connection


@pytest.mark.django_db
@pytest.mark.db_superuser
def test_check_db_role_rejects_roles_that_bypass_rls() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
        (privileged,) = cursor.fetchone()
    if not privileged:
        pytest.skip("test database role is already restricted")
    with pytest.raises(CommandError, match="can bypass row-level security"):
        call_command("check_db_role")


@pytest.mark.django_db
@pytest.mark.db_superuser
def test_check_db_role_accepts_restricted_role() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        (is_super,) = cursor.fetchone()
        if not is_super:
            pytest.skip("needs a superuser to create a temporary role")
        cursor.execute("CREATE ROLE pp_test_restricted NOLOGIN NOSUPERUSER NOBYPASSRLS")
        cursor.execute("SET ROLE pp_test_restricted")
    try:
        call_command("check_db_role")
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
            cursor.execute("DROP ROLE pp_test_restricted")
