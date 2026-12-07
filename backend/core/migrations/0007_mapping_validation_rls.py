"""Row-level security for the mapping and validation tables."""

from django.db import migrations

from core.rls import disable_tenant_rls, enable_tenant_rls

TABLES = ["core_savedmapping", "core_validationrun", "core_validationissue"]


class Migration(migrations.Migration):
    dependencies = [("core", "0006_mapping_validation")]

    operations = [
        migrations.RunSQL(
            "\n".join(enable_tenant_rls(t) for t in TABLES),
            "\n".join(disable_tenant_rls(t) for t in reversed(TABLES)),
        )
    ]
