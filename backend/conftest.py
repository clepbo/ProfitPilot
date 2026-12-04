from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _celery_eager(settings: pytest.FixtureRequest) -> None:
    """Run Celery tasks inline in tests; no broker needed."""
    from config.celery import app

    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Rate-limit counters live in the cache; start every test from zero."""
    from django.core.cache import cache

    cache.clear()


# --- Row-level security in tests --------------------------------------------------
# CI connects as a Postgres superuser (needed to create the test database), and
# superusers skip RLS. So every database test switches to a restricted role,
# like the real app role, inside its transaction. The switch is undone when
# the test's transaction rolls back. Mark a test `db_superuser` to opt out.

TEST_APP_ROLE = "pp_test_app"
_restricted_role_ready = False


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup: None, django_db_blocker: Any) -> None:
    global _restricted_role_ready
    from django.db import connection

    with django_db_blocker.unblock(), connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
        (privileged,) = cursor.fetchone()
        if not privileged:
            return  # already restricted, e.g. a local owner role without BYPASSRLS
        cursor.execute(
            f"""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{TEST_APP_ROLE}') THEN
                CREATE ROLE {TEST_APP_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS;
              END IF;
            END $$;
            GRANT USAGE ON SCHEMA public TO {TEST_APP_ROLE};
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public
              TO {TEST_APP_ROLE};
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {TEST_APP_ROLE};
            """
        )
    _restricted_role_ready = True


@pytest.fixture(autouse=True)
def _restricted_db_role(request: pytest.FixtureRequest) -> None:
    marker = request.node.get_closest_marker("django_db")
    if marker is None or marker.kwargs.get("transaction"):
        return
    if request.node.get_closest_marker("db_superuser"):
        return
    request.getfixturevalue("db")
    if not _restricted_role_ready:
        return
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(f"SET ROLE {TEST_APP_ROLE}")
