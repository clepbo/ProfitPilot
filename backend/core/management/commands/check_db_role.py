"""
Refuse to run the app as a database role that can bypass row-level security.

Tenant isolation (PRD section 9, acceptance criterion 11) relies on Postgres
RLS. A superuser or a role with BYPASSRLS skips every policy without any
error, so this check runs before each deploy and fails it loudly instead.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Fail if the application database role is a superuser or has BYPASSRLS."

    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles"
                " WHERE rolname = current_user"
            )
            row = cursor.fetchone()
        if row is None:
            raise CommandError("Could not read the current database role")
        role, is_super, bypass_rls = row
        if is_super or bypass_rls:
            raise CommandError(
                f"Database role {role!r} can bypass row-level security "
                f"(superuser={is_super}, bypassrls={bypass_rls}). "
                "Point DATABASE_URL at the restricted application role."
            )
        self.stdout.write(self.style.SUCCESS(f"Database role {role!r} is subject to RLS."))
