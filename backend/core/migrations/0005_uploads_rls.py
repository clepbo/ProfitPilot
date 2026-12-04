"""Row-level security for the upload tables, and the storage usage row."""

from django.db import migrations

from core.rls import disable_tenant_rls, enable_tenant_rls

TABLES = ["core_dataupload", "core_sourcefile", "core_job"]

FORWARD = (
    "\n".join(enable_tenant_rls(t) for t in TABLES)
    + """
INSERT INTO core_storageusage (id, bytes_used, updated_at) VALUES (1, 0, now())
  ON CONFLICT (id) DO NOTHING;
"""
)
BACKWARD = "DELETE FROM core_storageusage;\n" + "\n".join(
    disable_tenant_rls(t) for t in reversed(TABLES)
)


class Migration(migrations.Migration):
    dependencies = [("core", "0004_uploads")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
