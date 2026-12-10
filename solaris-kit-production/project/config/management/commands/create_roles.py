"""
``python manage.py create_roles``

Creates the role groups «Кладовщик», «Технолог», «Менеджер». The Administrator
role is a Django superuser (``createsuperuser``). The command is safe to run
many times.
"""
from django.core.management.base import BaseCommand

from config.roles import ensure_roles


class Command(BaseCommand):
    help = "Create the role groups: Кладовщик, Технолог, Менеджер."

    def handle(self, *args, **options):
        for group, created in ensure_roles():
            state = "создана" if created else "уже существует"
            self.stdout.write(f"Группа «{group.name}»: {state}")
        self.stdout.write(self.style.SUCCESS("Роли готовы."))
