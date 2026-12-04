from unittest import mock

import pytest
from django.test import Client


def test_liveness_needs_no_dependencies(client: Client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_readiness_ok_when_all_checks_pass(client: Client) -> None:
    with (
        mock.patch("core.health.check_redis"),
        mock.patch("core.health.check_storage"),
        mock.patch.dict(
            "core.health.CHECKS",
            {"redis": lambda: None, "storage": lambda: None},
        ),
    ):
        response = client.get("/api/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": True, "redis": True, "storage": True},
    }


@pytest.mark.django_db
def test_readiness_503_without_leaking_error_details(client: Client) -> None:
    def broken() -> None:
        raise ConnectionError("redis://secret-host:6379 password=hunter2")

    with mock.patch.dict("core.health.CHECKS", {"redis": broken, "storage": lambda: None}):
        response = client.get("/api/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["checks"]["redis"] is False
    assert "hunter2" not in response.content.decode()
    assert "secret-host" not in response.content.decode()
