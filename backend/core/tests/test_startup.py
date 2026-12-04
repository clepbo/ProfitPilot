"""manage.py startup: what a cold start runs before the port opens."""

from typing import Any
from unittest import mock

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command


def test_startup_refuses_without_migrate_database() -> None:
    # Tests define no "migrate" alias, like a deploy missing DATABASE_MIGRATE_URL.
    with pytest.raises(CommandError, match="DATABASE_MIGRATE_URL is not set"):
        call_command("startup")


def test_startup_migrates_as_owner_then_checks_role_and_deploy_settings() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def record(name: str, *args: Any, **kwargs: Any) -> None:
        calls.append((name, kwargs))

    with (
        mock.patch.dict(settings.DATABASES, {"migrate": settings.DATABASES["default"]}),
        mock.patch("core.management.commands.startup.call_command", side_effect=record),
    ):
        call_command("startup")

    assert [name for name, _ in calls] == ["migrate", "check_db_role", "check"]
    assert calls[0][1]["database"] == "migrate"
    assert calls[2][1] == {"deploy": True, "fail_level": "WARNING"}


def test_startup_stops_when_a_step_fails() -> None:

    def fail_role_check(name: str, *args: Any, **kwargs: Any) -> None:
        if name == "check_db_role":
            raise CommandError("can bypass row-level security")

    with (
        mock.patch.dict(settings.DATABASES, {"migrate": settings.DATABASES["default"]}),
        mock.patch("core.management.commands.startup.call_command", side_effect=fail_role_check),
        pytest.raises(CommandError, match="bypass"),
    ):
        call_command("startup")
