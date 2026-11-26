from django.db import migrations


def install(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            """CREATE FUNCTION atelier_reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'audit is append-only'; END; $$;
        CREATE TRIGGER atelier_audit_guard BEFORE UPDATE OR DELETE ON core_audit FOR EACH ROW EXECUTE FUNCTION atelier_reject_audit_change();"""
        )


def remove(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER IF EXISTS atelier_audit_guard ON core_audit; DROP FUNCTION IF EXISTS atelier_reject_audit_change();"
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(install, remove)]
