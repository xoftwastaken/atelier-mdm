from django.db import migrations


def install(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            """CREATE TRIGGER atelier_platform_audit_guard BEFORE UPDATE OR DELETE ON core_platformevent FOR EACH ROW EXECUTE FUNCTION atelier_reject_audit_change();"""
        )


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS atelier_platform_audit_guard ON core_platformevent;"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0003_alter_user_options_comment_moderation_hidden_and_more")
    ]
    operations = [migrations.RunPython(install, remove)]
