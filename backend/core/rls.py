"""SQL for Postgres row-level security (tenant isolation, layer 2).

Policies read three transaction-local settings that core.workspaces.tenancy
sets: `app.business_id`, `app.user_id` and `app.user_email`. When none is
set, every policy evaluates to false and tenant tables look empty.

FORCE ROW LEVEL SECURITY makes policies apply to the table owner too. The
migration role on Neon has BYPASSRLS anyway; the app role never does
(`manage.py check_db_role`).

For a new tenant table (a TenantModel subclass), add a migration with
`migrations.RunSQL(enable_tenant_rls("<table>"), disable_tenant_rls("<table>"))`.
core/tests/test_rls.py fails until you do.
"""

from __future__ import annotations

BUSINESS = "NULLIF(current_setting('app.business_id', true), '')::uuid"
USER = "NULLIF(current_setting('app.user_id', true), '')::uuid"
EMAIL = "NULLIF(current_setting('app.user_email', true), '')"


def enable_tenant_rls(table: str, column: str = "business_id") -> str:
    """The standard policy: rows of the active business only, for every command."""
    return f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING ({column} = {BUSINESS})
  WITH CHECK ({column} = {BUSINESS});
"""


def disable_tenant_rls(table: str) -> str:
    return f"""
DROP POLICY IF EXISTS tenant_isolation ON {table};
ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;
ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;
"""
