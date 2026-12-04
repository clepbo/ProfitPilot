"""Row-level security for the workspace tables. See core/rls.py."""

from django.db import migrations

from core.rls import BUSINESS, EMAIL, USER, disable_tenant_rls, enable_tenant_rls

OPEN_INVITE = "accepted_at IS NULL AND revoked_at IS NULL"

# Built only from constants in core.rls; no user input reaches this SQL.
FORWARD = f"""
{enable_tenant_rls("core_membership")}
-- A user may list their own memberships in every business (the switcher).
CREATE POLICY own_memberships ON core_membership FOR SELECT
  USING (user_id = {USER});

{enable_tenant_rls("core_invitation")}
-- A verified user may see open invitations addressed to their email.
CREATE POLICY addressed_to_me ON core_invitation FOR SELECT
  USING (lower(email) = {EMAIL} AND {OPEN_INVITE});

{enable_tenant_rls("core_business", column="id")}
-- Businesses the user belongs to or is invited to (name only is shown).
CREATE POLICY member_or_invited ON core_business FOR SELECT
  USING (
    EXISTS (SELECT 1 FROM core_membership m
            WHERE m.business_id = core_business.id AND m.user_id = {USER})
    OR EXISTS (SELECT 1 FROM core_invitation i
               WHERE i.business_id = core_business.id AND lower(i.email) = {EMAIL}
                 AND i.accepted_at IS NULL AND i.revoked_at IS NULL)
  );

-- Audit log: append-only. There is no UPDATE or DELETE policy, so the app
-- role can never change or remove an event.
ALTER TABLE core_auditevent ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_auditevent FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_read ON core_auditevent FOR SELECT
  USING (business_id = {BUSINESS}
         OR (business_id IS NULL AND actor_id = {USER}));
CREATE POLICY audit_append ON core_auditevent FOR INSERT
  WITH CHECK (business_id = {BUSINESS}
              OR (business_id IS NULL AND actor_id = {USER}));
"""

BACKWARD = f"""
DROP POLICY IF EXISTS audit_append ON core_auditevent;
DROP POLICY IF EXISTS audit_read ON core_auditevent;
ALTER TABLE core_auditevent NO FORCE ROW LEVEL SECURITY;
ALTER TABLE core_auditevent DISABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS member_or_invited ON core_business;
{disable_tenant_rls("core_business")}
DROP POLICY IF EXISTS addressed_to_me ON core_invitation;
{disable_tenant_rls("core_invitation")}
DROP POLICY IF EXISTS own_memberships ON core_membership;
{disable_tenant_rls("core_membership")}
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0002_workspaces")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
