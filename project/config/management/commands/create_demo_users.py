"""
``python manage.py create_demo_users``

Creates one TEST user per role for local demonstration and for the README.
These accounts are for a local development database only, therefore the command
refuses to run when DEBUG is off (use --force to override on purpose).

Logins: demo_admin (superuser), storekeeper, technologist, manager.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from config.roles import GROUP_MANAGER, GROUP_STOREKEEPER, GROUP_TECHNOLOGIST, ensure_roles

DEFAULT_DEMO_PASSWORD = "Solaris-demo-2026"

DEMO_USERS = (
    # username, first name, last name, group (None = administrator)
    ("demo_admin", "Админ", "Демо", None),
    ("storekeeper", "Склад", "Демо", GROUP_STOREKEEPER),
    ("technologist", "Технолог", "Демо", GROUP_TECHNOLOGIST),
    ("manager", "Менеджер", "Демо", GROUP_MANAGER),
)


class Command(BaseCommand):
    help = "Create demo users (one per role) for local testing. Local use only."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default=DEFAULT_DEMO_PASSWORD,
            help=f"Password for all demo users (default: {DEFAULT_DEMO_PASSWORD}).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Run even if DEBUG is False (never do this on a real server).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "Демо-пользователи создаются только при DEBUG=True (локальная разработка)."
            )

        groups = {group.name: group for group, _ in ensure_roles()}
        user_model = get_user_model()

        for username, first_name, last_name, group_name in DEMO_USERS:
            user, created = user_model.objects.get_or_create(
                username=username,
                defaults={"first_name": first_name, "last_name": last_name},
            )
            user.is_active = True
            user.is_superuser = group_name is None
            user.is_staff = group_name is None
            user.set_password(options["password"])
            user.save()
            user.groups.clear()
            if group_name is not None:
                user.groups.add(groups[group_name])
            role = "Администратор" if group_name is None else group_name
            state = "создан" if created else "обновлён"
            self.stdout.write(f"Пользователь {username} ({role}): {state}")

        self.stdout.write(
            self.style.SUCCESS(f"Демо-пользователи готовы. Пароль: {options['password']}")
        )
