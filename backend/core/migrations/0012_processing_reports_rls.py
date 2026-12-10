"""Row-level security for the processing tables, and dataset versions that
can't be changed once written (issue #36)."""

from django.db import migrations

from core.rls import disable_tenant_rls, enable_tenant_rls

TABLES = ["core_datasetversion", "core_reportrun", "core_reportfact"]

IMMUTABLE = """
CREATE OR REPLACE FUNCTION core_refuse_update() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'rows of % are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER core_datasetversion_immutable
  BEFORE UPDATE ON core_datasetversion
  FOR EACH ROW EXECUTE FUNCTION core_refuse_update();
"""

MUTABLE = """
DROP TRIGGER IF EXISTS core_datasetversion_immutable ON core_datasetversion;
DROP FUNCTION IF EXISTS core_refuse_update();
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0011_processing_reports")]

    operations = [
        migrations.RunSQL(
            "\n".join(enable_tenant_rls(t) for t in TABLES),
            "\n".join(disable_tenant_rls(t) for t in reversed(TABLES)),
        ),
        migrations.RunSQL(IMMUTABLE, MUTABLE),
    ]
