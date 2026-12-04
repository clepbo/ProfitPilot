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
