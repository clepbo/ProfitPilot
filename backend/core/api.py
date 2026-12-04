from django.http import HttpRequest
from ninja import Router, Schema, Status

from core import health

router = Router(tags=["health"])


class LiveOut(Schema):
    status: str


class ReadyOut(Schema):
    status: str
    checks: dict[str, bool]


@router.get("/health", response=LiveOut, auth=None)
def liveness(request: HttpRequest) -> LiveOut:
    """The process is up. Touches no dependencies, so it is cheap for host probes."""
    return LiveOut(status="ok")


@router.get("/health/ready", response={200: ReadyOut, 503: ReadyOut}, auth=None)
def readiness(request: HttpRequest) -> Status[ReadyOut]:
    """Database, Redis and object storage are reachable. Returns 503 if any is not."""
    checks = health.run_checks()
    ok = all(checks.values())
    return Status(200 if ok else 503, ReadyOut(status="ok" if ok else "degraded", checks=checks))
