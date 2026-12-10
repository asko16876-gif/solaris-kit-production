"""
``python manage.py seed_warehouse``

Fills the database with demo data: 5 suppliers, 15 raw materials and one receipt for
every material (the stock appears through the real ``receive_material`` service).
The command is idempotent: a second run creates nothing new and does not add stock.
Run it AFTER ``create_demo_users`` and BEFORE ``seed_production``.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from config.seed_utils import get_seed_user
from warehouse.models import RawMaterial, Supplier
from warehouse.seed_data import (
    DEMO_EXCHANGE_RATE,
    RAW_MATERIALS,
    RECEIVED_DAYS_AGO,
    SUPPLIERS,
)
from warehouse.services import receive_material


class Command(BaseCommand):
    help = "Create demo suppliers (5), raw materials (15) and their receipts."

    @transaction.atomic
    def handle(self, *args, **options):
        user = get_seed_user("storekeeper")
        today = timezone.localdate()

        suppliers = {}
        suppliers_created = 0
        for data in SUPPLIERS:
            supplier, created = Supplier.objects.get_or_create(
                name=data["name"],
                defaults={
                    "country": data["country"],
                    "phone": data["phone"],
                    "email": data["email"],
                },
            )
            suppliers[supplier.name] = supplier
            suppliers_created += int(created)

        materials_created = 0
        receipts_created = 0
        for data in RAW_MATERIALS:
            supplier = suppliers[data["supplier"]]
            material, created = RawMaterial.objects.get_or_create(
                name=data["name"],
                defaults={
                    "unit": data["unit"],
                    "min_quantity": data["min"],
                    "supplier": supplier,
                },
            )
            materials_created += int(created)
            if material.receipts.exists():
                continue  # already stocked by an earlier run
            receive_material(
                material=material,
                supplier=supplier,
                quantity=data["quantity"],
                price_per_unit=data["price"],
                exchange_rate=DEMO_EXCHANGE_RATE,
                received_by=user,
                received_at=today - timedelta(days=RECEIVED_DAYS_AGO),
                expiry_date=today + timedelta(days=data["expiry_days"]),
            )
            receipts_created += 1

        self.stdout.write(f"Поставщики: создано {suppliers_created} из {len(SUPPLIERS)}")
        self.stdout.write(f"Сырьё: создано {materials_created} из {len(RAW_MATERIALS)}")
        self.stdout.write(f"Поступления: создано {receipts_created}")
        self.stdout.write(self.style.SUCCESS("Данные склада готовы."))
