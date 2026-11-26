from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0004_platform_audit_guard"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="avatar",
            field=models.ImageField(blank=True, null=True, upload_to="avatars/"),
        ),
    ]
