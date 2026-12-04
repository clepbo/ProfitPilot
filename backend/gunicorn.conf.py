"""gunicorn settings for the API container (bin/start.sh).

preload_app imports Django once in the master and shares it with the workers,
instead of every worker importing it again. On a free instance (0.1 CPU) that
import is the slowest part of a cold start.
"""

import os
from typing import Any

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
timeout = 60
accesslog = "-"
preload_app = True


def on_starting(server: Any) -> None:
    """Migrate and run the safety checks before the port opens.

    Runs in the master, once per start. If it raises, gunicorn exits and the
    deploy (or the wake-up) fails instead of serving with a bad configuration.
    Only bin/start.sh sets RUN_STARTUP_TASKS, so the Celery worker and local
    tools that import this file skip it.
    """
    if os.environ.get("RUN_STARTUP_TASKS") != "1":
        return
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from django.core.management import call_command

    call_command("startup")
