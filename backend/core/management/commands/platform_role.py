from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.models import Group, Permission
from core.models import User


class Command(BaseCommand):
    help = (
        "Assign or revoke an explicit platform role. Never exposed through tenant API."
    )

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("role", choices=["moderator", "administrator"])
        parser.add_argument("--revoke", action="store_true")

    def handle(self, *args, **options):
        try:
            u = User.objects.get(email__iexact=options["email"])
        except User.DoesNotExist:
            raise CommandError("User with this email does not exist.")
        codes = (
            ["moderate_platform"]
            if options["role"] == "moderator"
            else ["moderate_platform", "manage_platform_users", "review_organizations"]
        )
        group, _ = Group.objects.get_or_create(name="platform:" + options["role"])
        group.permissions.set(
            Permission.objects.filter(
                content_type__app_label="core",
                content_type__model="user",
                codename__in=codes,
            )
        )
        if options["revoke"]:
            u.groups.remove(group)
        else:
            u.groups.add(group)
            u.is_staff = True
            u.save(update_fields=["is_staff"])
        self.stdout.write(
            self.style.SUCCESS(
                "Platform role updated. Re-enter with MFA for critical actions."
            )
        )
