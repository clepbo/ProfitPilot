"""
Everything that must succeed before the API serves traffic, in one process.

Render's free plan has no pre-deploy step, and it stops idle instances, so
these steps run on every cold start. They used to be three `manage.py` calls,
and each one paid Django's import time again (about ten seconds each on a
fraction of a CPU). gunicorn now runs this command once in its master process
(`gunicorn.conf.py`), before it opens the port:

1. Apply migrations as the schema owner (the "migrate" database alias, from
   DATABASE_MIGRATE_URL). The application role cannot change the schema.
2. Refuse to start if the application role can bypass row-level security.
3. Run Django's deployment checks; any warning stops the start.
"""

from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections


class Command(BaseCommand):
    help = "Migrate (as the schema owner), check the app DB role, run deploy checks."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--skip-deploy-checks",
            action="store_true",
            help="Skip `check --deploy` (for local development, where it always warns).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if "migrate" not in settings.DATABASES:
            raise CommandError("DATABASE_MIGRATE_URL is not set")
        try:
            call_command("migrate", database="migrate", interactive=False, verbosity=1)
            call_command("check_db_role")
            if not options["skip_deploy_checks"]:
                call_command("check", deploy=True, fail_level="WARNING")
        finally:
            # gunicorn forks its workers after this; they must not inherit
            # open database sockets.
            connections.close_all()
