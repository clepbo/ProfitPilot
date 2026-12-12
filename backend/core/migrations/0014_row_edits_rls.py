"""Row-level security for edits made in the app."""

from django.db import migrations

from core.rls import disable_tenant_rls, enable_tenant_rls


class Migration(migrations.Migration):
    dependencies = [("core", "0013_row_edits")]

    operations = [
        migrations.RunSQL(enable_tenant_rls("core_rowedit"), disable_tenant_rls("core_rowedit")),
    ]
