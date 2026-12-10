"""
Tests of the warehouse app (owner: Architect).

They run on PostgreSQL only (the project forbids SQLite): ``python manage.py test warehouse``.
"""
import threading
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from config.roles import (
    GROUP_MANAGER,
    GROUP_STOREKEEPER,
    GROUP_TECHNOLOGIST,
    ensure_roles,
)

from . import selectors
from .forms import MaterialReceiptForm, RawMaterialForm, SupplierForm
from .models import (
    MaterialConsumption,
    MaterialConsumptionLine,
    MaterialReceipt,
    RawMaterial,
    Supplier,
)
from .services import (
    DuplicateConsumptionError,
    InsufficientStockError,
    InvalidReceiptError,
    InvalidRequirementError,
    WarehouseServiceError,
    check_materials_available,
    consume_materials,
    receive_material,
)

User = get_user_model()
D = Decimal
PASSWORD = "test-pass-12345"


def make_supplier(name="Тестовый поставщик", **kwargs):
    return Supplier.objects.create(name=name, **kwargs)


def make_material(name="Аскорбиновая кислота", supplier=None, unit=RawMaterial.Unit.KG,
                  stock="0", minimum="0"):
    if supplier is None:
        supplier = Supplier.objects.get_or_create(name="Основной поставщик")[0]
    return RawMaterial.objects.create(
        name=name,
        unit=unit,
        supplier=supplier,
        quantity_in_stock=D(stock),
        min_quantity=D(minimum),
    )


class WarehouseTestCase(TestCase):
    """Creates the role groups and one user per role."""

    @classmethod
    def setUpTestData(cls):
        groups = {group.name: group for group, _ in ensure_roles()}

        def user(username, group_name=None, superuser=False):
            if superuser:
                return User.objects.create_superuser(username, password=PASSWORD)
            created = User.objects.create_user(username, password=PASSWORD)
            if group_name:
                created.groups.add(groups[group_name])
            return created

        cls.storekeeper = user("store", GROUP_STOREKEEPER)
        cls.technologist = user("tech", GROUP_TECHNOLOGIST)
        cls.manager = user("mgr", GROUP_MANAGER)
        cls.admin = user("root", superuser=True)

    def login(self, user):
        self.client.force_login(user)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class ModelTests(WarehouseTestCase):
    def test_supplier_name_is_unique(self):
        make_supplier("ChemPharma")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_supplier("ChemPharma")

    def test_supplier_is_active_by_default(self):
        self.assertTrue(make_supplier().is_active)

    def test_low_stock_is_strictly_below_minimum(self):
        self.assertTrue(make_material("A", stock="9.999", minimum="10").is_low_stock)
        self.assertFalse(make_material("B", stock="10", minimum="10").is_low_stock)
        self.assertFalse(make_material("C", stock="0", minimum="0").is_low_stock)

    def test_shortfall(self):
        self.assertEqual(make_material("A", stock="4", minimum="10").shortfall, D("6"))
        self.assertEqual(make_material("B", stock="20", minimum="10").shortfall, D("0"))

    def test_negative_stock_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_material("A", stock="-1")

    def test_negative_minimum_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_material("A", minimum="-1")

    def test_units_have_russian_labels(self):
        labels = dict(RawMaterial.Unit.choices)
        self.assertEqual(labels, {"kg": "кг", "g": "г", "l": "л", "pcs": "шт"})

    def _default_material(self):
        return RawMaterial.objects.filter(name="Аскорбиновая кислота").first() or make_material()

    def _receipt(self, **overrides):
        material = self._default_material()
        values = dict(
            material=material,
            supplier=material.supplier,
            quantity=D("10"),
            price_per_unit=D("2.5"),
            exchange_rate=D("12600"),
            received_by=self.storekeeper,
        )
        values.update(overrides)
        return MaterialReceipt.objects.create(**values)

    def test_receipt_totals_in_dollars_and_sums(self):
        receipt = self._receipt()
        self.assertEqual(receipt.total_usd, D("25.00"))
        self.assertEqual(receipt.price_per_unit_uzs, D("31500.00"))
        self.assertEqual(receipt.total_uzs, D("315000"))

    def test_receipt_totals_round_half_up_without_float(self):
        receipt = self._receipt(
            quantity=D("3"), price_per_unit=D("0.0125"), exchange_rate=D("12650.50")
        )
        self.assertEqual(receipt.total_usd, D("0.04"))  # 0.0375 -> 0.04
        self.assertEqual(receipt.price_per_unit_uzs, D("158.13"))
        self.assertEqual(receipt.total_uzs, D("474"))  # 474.39375

    def test_receipt_cannot_be_changed_or_deleted(self):
        receipt = self._receipt()
        receipt.quantity = D("999")
        with self.assertRaises(ValidationError):
            receipt.save()
        with self.assertRaises(ValidationError):
            receipt.delete()
        self.assertTrue(MaterialReceipt.objects.filter(pk=receipt.pk, quantity=D("10")).exists())

    def test_receipt_expiry_before_receipt_date_is_invalid(self):
        today = timezone.localdate()
        material = make_material()
        receipt = MaterialReceipt(
            material=material,
            supplier=material.supplier,
            quantity=D("1"),
            price_per_unit=D("1"),
            exchange_rate=D("12600"),
            received_at=today,
            expiry_date=today - timedelta(days=1),
            received_by=self.storekeeper,
        )
        with self.assertRaises(ValidationError) as caught:
            receipt.full_clean()
        self.assertIn("expiry_date", caught.exception.message_dict)

    def test_receipt_database_constraints(self):
        for overrides in (
            {"quantity": D("0")},
            {"price_per_unit": D("-1")},
            {"exchange_rate": D("0")},
        ):
            with self.subTest(**{k: str(v) for k, v in overrides.items()}):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self._receipt(**overrides)

    def test_days_until_expiry(self):
        today = timezone.localdate()
        self.assertEqual(self._receipt(expiry_date=today + timedelta(days=5)).days_until_expiry, 5)
        self.assertIsNone(self._receipt(expiry_date=None).days_until_expiry)

    def test_consumption_reference_is_unique(self):
        MaterialConsumption.objects.create(reference="batch:1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            MaterialConsumption.objects.create(reference="batch:1")


# ---------------------------------------------------------------------------
# Forms
# ---------------------------------------------------------------------------
class FormTests(WarehouseTestCase):
    def test_supplier_form_rejects_duplicate_name(self):
        make_supplier("ChemPharma")
        form = SupplierForm({"name": "ChemPharma", "is_active": "on"})
        self.assertFalse(form.is_valid())
        self.assertIn("name", form.errors)

    def test_raw_material_form_has_no_stock_field(self):
        form = RawMaterialForm()
        self.assertNotIn("quantity_in_stock", form.fields)
        self.assertEqual(set(form.fields), {"name", "unit", "min_quantity", "supplier"})

    def test_raw_material_form_offers_only_active_suppliers_for_new_records(self):
        active = make_supplier("Active")
        inactive = make_supplier("Inactive", is_active=False)
        queryset = RawMaterialForm().fields["supplier"].queryset
        self.assertIn(active, queryset)
        self.assertNotIn(inactive, queryset)

    def test_raw_material_form_keeps_current_inactive_supplier(self):
        inactive = make_supplier("Inactive", is_active=False)
        material = make_material(supplier=inactive)
        self.assertIn(inactive, RawMaterialForm(instance=material).fields["supplier"].queryset)

    def test_raw_material_form_rejects_negative_minimum(self):
        supplier = make_supplier()
        form = RawMaterialForm(
            {"name": "X", "unit": "kg", "min_quantity": "-1", "supplier": supplier.pk}
        )
        self.assertFalse(form.is_valid())

    def _receipt_data(self, **overrides):
        material = RawMaterial.objects.filter(name="Аскорбиновая кислота").first() or make_material()
        data = {
            "material": material.pk,
            "supplier": material.supplier.pk,
            "quantity": "10",
            "price_per_unit": "2.5",
            "exchange_rate": "12600",
            "received_at": timezone.localdate().isoformat(),
            "expiry_date": "",
        }
        data.update(overrides)
        return data

    def test_receipt_form_valid(self):
        self.assertTrue(MaterialReceiptForm(self._receipt_data()).is_valid())

    def test_receipt_form_requires_exchange_rate(self):
        form = MaterialReceiptForm(self._receipt_data(exchange_rate=""))
        self.assertFalse(form.is_valid())
        self.assertIn("exchange_rate", form.errors)

    def test_receipt_form_rejects_bad_numbers(self):
        for field, value in (("quantity", "0"), ("quantity", "-5"), ("price_per_unit", "-1"),
                             ("exchange_rate", "0"), ("quantity", "1.2345")):
            with self.subTest(field=field, value=value):
                form = MaterialReceiptForm(self._receipt_data(**{field: value}))
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_receipt_form_rejects_expiry_before_receipt(self):
        today = timezone.localdate()
        form = MaterialReceiptForm(
            self._receipt_data(
                received_at=today.isoformat(), expiry_date=(today - timedelta(days=1)).isoformat()
            )
        )
        self.assertFalse(form.is_valid())
        self.assertIn("expiry_date", form.errors)

    def test_receipt_form_offers_only_active_suppliers(self):
        make_supplier("Active")
        make_supplier("Inactive", is_active=False)
        names = set(MaterialReceiptForm().fields["supplier"].queryset.values_list("name", flat=True))
        self.assertIn("Active", names)
        self.assertNotIn("Inactive", names)

    def test_inactive_supplier_is_rejected_in_receipt(self):
        inactive = make_supplier("Inactive", is_active=False)
        form = MaterialReceiptForm(self._receipt_data(supplier=inactive.pk))
        self.assertFalse(form.is_valid())
        self.assertIn("supplier", form.errors)


# ---------------------------------------------------------------------------
# Receipts: service and page
# ---------------------------------------------------------------------------
class ReceiveMaterialServiceTests(WarehouseTestCase):
    def setUp(self):
        self.material = make_material(stock="10")

    def _receive(self, **overrides):
        values = dict(
            material=self.material,
            supplier=self.material.supplier,
            quantity=D("2.5"),
            price_per_unit=D("6.5"),
            exchange_rate=D("12600"),
            received_by=self.storekeeper,
        )
        values.update(overrides)
        return receive_material(**values)

    def test_stock_increases_and_receipt_is_saved(self):
        receipt = self._receive()
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("12.500"))
        self.assertEqual(receipt.quantity, D("2.500"))
        self.assertEqual(receipt.price_per_unit, D("6.5000"))
        self.assertEqual(receipt.exchange_rate, D("12600.00"))
        self.assertEqual(receipt.received_by, self.storekeeper)
        self.assertEqual(receipt.received_at, timezone.localdate())

    def test_callers_instance_is_refreshed(self):
        self._receive()
        self.assertEqual(self.material.quantity_in_stock, D("12.500"))

    def test_several_receipts_accumulate_exactly(self):
        self._receive(quantity=D("0.1"))
        self._receive(quantity=D("0.2"))
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("10.300"))  # no float drift

    def test_expiry_date_is_stored(self):
        expiry = timezone.localdate() + timedelta(days=100)
        self.assertEqual(self._receive(expiry_date=expiry).expiry_date, expiry)

    def test_invalid_data_changes_nothing(self):
        today = timezone.localdate()
        bad_values = [
            {"quantity": 2.5},
            {"quantity": "2.5"},
            {"quantity": True},
            {"quantity": D("0")},
            {"quantity": D("-1")},
            {"quantity": D("1.2345")},
            {"quantity": D("NaN")},
            {"quantity": D("1E+15")},
            {"price_per_unit": D("-0.01")},
            {"price_per_unit": 6.5},
            {"exchange_rate": D("0")},
            {"exchange_rate": D("12600.123")},
            {"expiry_date": today - timedelta(days=1)},
        ]
        for overrides in bad_values:
            with self.subTest(overrides=repr(overrides)):
                with self.assertRaises(InvalidReceiptError):
                    self._receive(**overrides)
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("10"))
        self.assertEqual(MaterialReceipt.objects.count(), 0)

    def test_unknown_material(self):
        ghost = make_material("Призрак")
        ghost_pk = ghost.pk
        ghost.delete()
        ghost.pk = ghost_pk
        with self.assertRaises(InvalidReceiptError):
            self._receive(material=ghost)

    def test_errors_are_warehouse_service_errors_with_text(self):
        with self.assertRaises(WarehouseServiceError) as caught:
            self._receive(quantity=D("0"))
        self.assertIn("Количество", str(caught.exception))


class ReceiptCreateViewTests(WarehouseTestCase):
    def setUp(self):
        self.material = make_material(stock="10")
        self.url = reverse("warehouse:receipt_create")

    def _post(self, **overrides):
        data = {
            "material": self.material.pk,
            "supplier": self.material.supplier.pk,
            "quantity": "5.5",
            "price_per_unit": "6.5",
            "exchange_rate": "12650.50",
            "received_at": timezone.localdate().isoformat(),
            "expiry_date": (timezone.localdate() + timedelta(days=365)).isoformat(),
        }
        data.update(overrides)
        return self.client.post(self.url, data)

    def test_storekeeper_creates_receipt_and_stock_grows(self):
        self.login(self.storekeeper)
        response = self._post()
        receipt = MaterialReceipt.objects.get()
        self.assertRedirects(response, receipt.get_absolute_url())
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("15.500"))
        self.assertEqual(receipt.received_by, self.storekeeper)
        self.assertEqual(receipt.exchange_rate, D("12650.50"))

    def test_success_message_is_shown(self):
        self.login(self.storekeeper)
        response = self._post()
        texts = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any("остаток увеличен" in text for text in texts))

    def test_exchange_rate_is_required_and_nothing_is_saved(self):
        self.login(self.storekeeper)
        response = self._post(exchange_rate="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Обязательное поле")
        self.assertEqual(MaterialReceipt.objects.count(), 0)
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("10"))

    def test_form_page_is_prefilled_from_material_link(self):
        self.login(self.storekeeper)
        response = self.client.get(f"{self.url}?material={self.material.pk}")
        form = response.context["form"]
        self.assertEqual(form.initial["material"], self.material)
        self.assertEqual(form.initial["supplier"], self.material.supplier)
        self.assertNotContains(response, 'value="12600')  # the rate is never guessed

    def test_service_error_is_shown_as_form_error(self):
        self.login(self.storekeeper)
        with mock.patch(
            "warehouse.views.receive_material", side_effect=InvalidReceiptError("Тестовая ошибка")
        ):
            response = self._post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Тестовая ошибка")

    def test_receipt_page_shows_dollars_and_sums(self):
        self.login(self.storekeeper)
        self._post()
        receipt = MaterialReceipt.objects.get()
        response = self.client.get(receipt.get_absolute_url())
        self.assertContains(response, "$")
        self.assertContains(response, "сум")
        self.assertContains(response, "12\u00a0650,5")

    def test_inactive_supplier_cannot_be_chosen(self):
        self.login(self.storekeeper)
        inactive = make_supplier("Inactive", is_active=False)
        response = self._post(supplier=inactive.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MaterialReceipt.objects.count(), 0)


# ---------------------------------------------------------------------------
# Write-off of raw materials (the contract of docs/INTEGRATION_CONTRACTS.md, section 4)
# ---------------------------------------------------------------------------
class ConsumeMaterialsTests(WarehouseTestCase):
    def setUp(self):
        supplier = make_supplier()
        self.vitamin_c = make_material("Аскорбиновая кислота", supplier, stock="10")
        self.gelatin = make_material("Желатин (капсулы)", supplier, stock="5")

    def stock(self, material):
        material.refresh_from_db()
        return material.quantity_in_stock

    def assert_nothing_changed(self):
        self.assertEqual(self.stock(self.vitamin_c), D("10"))
        self.assertEqual(self.stock(self.gelatin), D("5"))
        self.assertEqual(MaterialConsumption.objects.count(), 0)
        self.assertEqual(MaterialConsumptionLine.objects.count(), 0)

    def test_several_materials_are_written_off_in_one_operation(self):
        consumption = consume_materials(
            [(self.vitamin_c.pk, D("3.5")), (self.gelatin.pk, D("5"))], reference="batch:1"
        )
        self.assertEqual(self.stock(self.vitamin_c), D("6.500"))
        self.assertEqual(self.stock(self.gelatin), D("0"))
        self.assertEqual(consumption.reference, "batch:1")
        self.assertEqual(MaterialConsumption.objects.count(), 1)
        lines = {line.material_id: line.quantity for line in consumption.lines.all()}
        self.assertEqual(lines, {self.vitamin_c.pk: D("3.500"), self.gelatin.pk: D("5.000")})

    def test_repeated_material_is_summed(self):
        consumption = consume_materials(
            [(self.vitamin_c.pk, D("1")), (self.vitamin_c.pk, D("2"))], reference="batch:2"
        )
        self.assertEqual(self.stock(self.vitamin_c), D("7"))
        self.assertEqual(consumption.lines.count(), 1)
        self.assertEqual(consumption.lines.get().quantity, D("3"))

    def test_writing_off_exactly_all_the_stock_is_allowed(self):
        consume_materials([(self.gelatin.pk, D("5"))], reference="batch:3")
        self.assertEqual(self.stock(self.gelatin), D("0"))

    def test_decimal_arithmetic_has_no_float_drift(self):
        for index in range(3):
            consume_materials([(self.vitamin_c.pk, D("0.1"))], reference=f"batch:drift{index}")
        self.assertEqual(self.stock(self.vitamin_c), D("9.700"))

    def test_reference_is_trimmed(self):
        self.assertEqual(
            consume_materials([(self.gelatin.pk, D("1"))], reference="  batch:4  ").reference,
            "batch:4",
        )

    # ----- not enough stock --------------------------------------------------
    def test_shortage_message_names_the_material(self):
        with self.assertRaises(InsufficientStockError) as caught:
            consume_materials([(self.vitamin_c.pk, D("12.5"))], reference="batch:5")
        self.assertEqual(
            str(caught.exception),
            "Недостаточно сырья: «Аскорбиновая кислота» — нужно 12,5 кг, на складе 10 кг",
        )
        shortage = caught.exception.shortages[0]
        self.assertEqual(shortage.material_id, self.vitamin_c.pk)
        self.assertEqual(shortage.material_name, "Аскорбиновая кислота")
        self.assertEqual(shortage.unit, "кг")
        self.assertEqual(shortage.required, D("12.500"))
        self.assertEqual(shortage.available, D("10.000"))
        self.assert_nothing_changed()

    def test_all_shortages_are_reported_together(self):
        with self.assertRaises(InsufficientStockError) as caught:
            consume_materials(
                [(self.vitamin_c.pk, D("11")), (self.gelatin.pk, D("6"))], reference="batch:6"
            )
        self.assertEqual(len(caught.exception.shortages), 2)
        self.assertIn("Аскорбиновая кислота", str(caught.exception))
        self.assertIn("Желатин (капсулы)", str(caught.exception))
        self.assert_nothing_changed()

    def test_no_partial_write_off_when_only_one_material_is_short(self):
        with self.assertRaises(InsufficientStockError):
            consume_materials(
                [(self.vitamin_c.pk, D("4")), (self.gelatin.pk, D("5.001"))], reference="batch:7"
            )
        self.assert_nothing_changed()  # the sufficient material was NOT touched

    def test_failed_operation_does_not_burn_the_reference(self):
        with self.assertRaises(InsufficientStockError):
            consume_materials([(self.gelatin.pk, D("6"))], reference="batch:8")
        self.gelatin.quantity_in_stock = D("10")
        self.gelatin.save()
        consume_materials([(self.gelatin.pk, D("6"))], reference="batch:8")  # now it works
        self.assertEqual(self.stock(self.gelatin), D("4"))

    # ----- repeated operation --------------------------------------------------
    def test_same_reference_cannot_be_written_off_twice(self):
        consume_materials([(self.vitamin_c.pk, D("3"))], reference="batch:9")
        with self.assertRaises(DuplicateConsumptionError) as caught:
            consume_materials([(self.vitamin_c.pk, D("3"))], reference="batch:9")
        self.assertIn("batch:9", str(caught.exception))
        self.assertEqual(self.stock(self.vitamin_c), D("7"))  # decreased only once
        self.assertEqual(MaterialConsumption.objects.count(), 1)

    def test_duplicate_is_reported_even_if_stock_is_now_too_low(self):
        consume_materials([(self.gelatin.pk, D("5"))], reference="batch:10")
        with self.assertRaises(DuplicateConsumptionError):
            consume_materials([(self.gelatin.pk, D("5"))], reference="batch:10")

    # ----- invalid input --------------------------------------------------------
    def test_invalid_requirements_are_rejected_and_change_nothing(self):
        good_id = self.vitamin_c.pk
        bad_requirements = {
            "empty list": [],
            "None": None,
            "dict": {good_id: D("1")},
            "string": "abc",
            "item is not a pair": [good_id],
            "item has 3 parts": [(good_id, D("1"), "x")],
            "float quantity": [(good_id, 1.5)],
            "str quantity": [(good_id, "1")],
            "int quantity": [(good_id, 1)],
            "zero": [(good_id, D("0"))],
            "negative": [(good_id, D("-1"))],
            "4 decimal places": [(good_id, D("1.2345"))],
            "NaN": [(good_id, D("NaN"))],
            "infinity": [(good_id, D("Infinity"))],
            "id is a string": [("1", D("1"))],
            "id is a bool": [(True, D("1"))],
            "id is a float": [(1.0, D("1"))],
            "unknown id": [(good_id + 1000, D("1"))],
        }
        for label, requirements in bad_requirements.items():
            with self.subTest(label):
                with self.assertRaises(InvalidRequirementError):
                    consume_materials(requirements, reference="batch:bad")
        self.assert_nothing_changed()

    def test_unknown_material_message_names_the_number(self):
        with self.assertRaises(InvalidRequirementError) as caught:
            consume_materials([(999999, D("1"))], reference="batch:11")
        self.assertIn("№999999", str(caught.exception))

    def test_reference_is_required(self):
        for reference in (None, "", "   ", 5):
            with self.subTest(reference=reference):
                with self.assertRaises(InvalidRequirementError):
                    consume_materials([(self.vitamin_c.pk, D("1"))], reference=reference)
        self.assert_nothing_changed()

    # ----- atomicity inside the caller's transaction --------------------------------
    def test_write_off_is_rolled_back_with_the_callers_transaction(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                consume_materials([(self.vitamin_c.pk, D("3"))], reference="batch:12")
                raise RuntimeError("something later in the same transaction failed")
        self.assert_nothing_changed()

    # ----- read-only check -----------------------------------------------------------
    def test_check_materials_available_when_enough(self):
        self.assertEqual(
            check_materials_available([(self.vitamin_c.pk, D("10")), (self.gelatin.pk, D("5"))]), []
        )

    def test_check_materials_available_reports_shortages_without_writing(self):
        shortages = check_materials_available([(self.vitamin_c.pk, D("10.001"))])
        self.assertEqual([s.material_name for s in shortages], ["Аскорбиновая кислота"])
        self.assertEqual(shortages[0].available, D("10.000"))
        self.assert_nothing_changed()

    def test_check_materials_available_validates_input(self):
        with self.assertRaises(InvalidRequirementError):
            check_materials_available([(self.vitamin_c.pk, 1.5)])
        with self.assertRaises(InvalidRequirementError):
            check_materials_available([(999999, D("1"))])


class ConcurrencyTests(TransactionTestCase):
    """
    Real simultaneous connections to PostgreSQL. ``TransactionTestCase`` is needed,
    because the threads must see committed data (``TestCase`` keeps everything in one transaction).
    """

    def setUp(self):
        self.supplier = make_supplier()
        self.user = User.objects.create_user("store-thread", password=PASSWORD)

    def run_in_threads(self, jobs):
        barrier = threading.Barrier(len(jobs))
        outcomes = [None] * len(jobs)

        def worker(index, job):
            try:
                barrier.wait(timeout=15)
                job()
                outcomes[index] = "ok"
            except InsufficientStockError:
                outcomes[index] = "short"
            except DuplicateConsumptionError:
                outcomes[index] = "duplicate"
            except Exception as error:  # noqa: BLE001 - report anything unexpected to the assertion
                outcomes[index] = f"unexpected: {error!r}"
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(i, job)) for i, job in enumerate(jobs)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return outcomes

    def test_two_simultaneous_write_offs_cannot_overdraw_the_stock(self):
        material = make_material("Аскорбиновая кислота", self.supplier, stock="100")
        outcomes = self.run_in_threads([
            lambda: consume_materials([(material.pk, D("60"))], reference="thread:a"),
            lambda: consume_materials([(material.pk, D("60"))], reference="thread:b"),
        ])
        self.assertEqual(sorted(outcomes), ["ok", "short"])
        material.refresh_from_db()
        self.assertEqual(material.quantity_in_stock, D("40"))  # never negative, never 100 - 120

    def test_same_operation_started_twice_at_once_is_written_off_once(self):
        material = make_material("Аскорбиновая кислота", self.supplier, stock="100")
        outcomes = self.run_in_threads([
            lambda: consume_materials([(material.pk, D("10"))], reference="thread:same"),
            lambda: consume_materials([(material.pk, D("10"))], reference="thread:same"),
        ])
        self.assertEqual(sorted(outcomes), ["duplicate", "ok"])
        material.refresh_from_db()
        self.assertEqual(material.quantity_in_stock, D("90"))
        self.assertEqual(MaterialConsumption.objects.count(), 1)

    def test_simultaneous_receipts_do_not_lose_updates(self):
        material = make_material("Аскорбиновая кислота", self.supplier, stock="0")

        def receive():
            receive_material(
                material=RawMaterial.objects.get(pk=material.pk),
                supplier=self.supplier,
                quantity=D("5"),
                price_per_unit=D("1"),
                exchange_rate=D("12600"),
                received_by=self.user,
            )

        outcomes = self.run_in_threads([receive, receive, receive])
        self.assertEqual(outcomes, ["ok", "ok", "ok"])
        material.refresh_from_db()
        self.assertEqual(material.quantity_in_stock, D("15"))
        self.assertEqual(MaterialReceipt.objects.count(), 3)

    def test_opposite_order_of_materials_does_not_deadlock(self):
        first = make_material("Первое", self.supplier, stock="100")
        second = make_material("Второе", self.supplier, stock="100")
        outcomes = self.run_in_threads([
            lambda: consume_materials(
                [(first.pk, D("1")), (second.pk, D("1"))], reference="thread:ab"
            ),
            lambda: consume_materials(
                [(second.pk, D("1")), (first.pk, D("1"))], reference="thread:ba"
            ),
        ])
        self.assertEqual(outcomes, ["ok", "ok"])
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.quantity_in_stock, second.quantity_in_stock), (D("98"), D("98")))


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------
class AccessTests(WarehouseTestCase):
    def setUp(self):
        self.supplier = make_supplier()
        self.material = make_material(supplier=self.supplier, stock="5")
        self.receipt = receive_material(
            material=self.material, supplier=self.supplier, quantity=D("1"),
            price_per_unit=D("1"), exchange_rate=D("12600"), received_by=self.storekeeper,
        )
        pk = {"pk": self.material.pk}
        self.read_urls = [
            reverse("warehouse:material_list"),
            reverse("warehouse:material_detail", kwargs=pk),
            reverse("warehouse:supplier_list"),
            reverse("warehouse:supplier_detail", kwargs={"pk": self.supplier.pk}),
            reverse("warehouse:receipt_list"),
            reverse("warehouse:receipt_detail", kwargs={"pk": self.receipt.pk}),
            reverse("warehouse:low_stock"),
            reverse("warehouse:expiring"),
        ]
        self.write_urls = [
            reverse("warehouse:material_create"),
            reverse("warehouse:material_update", kwargs=pk),
            reverse("warehouse:material_delete", kwargs=pk),
            reverse("warehouse:supplier_create"),
            reverse("warehouse:supplier_update", kwargs={"pk": self.supplier.pk}),
            reverse("warehouse:supplier_delete", kwargs={"pk": self.supplier.pk}),
            reverse("warehouse:receipt_create"),
        ]

    def test_anonymous_is_redirected_to_login_everywhere(self):
        for url in self.read_urls + self.write_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertRedirects(
                    response, f"{reverse('login')}?next={url}", fetch_redirect_response=False
                )

    def test_every_logged_in_user_can_read(self):
        for user in (self.storekeeper, self.technologist, self.manager, self.admin):
            self.login(user)
            for url in self.read_urls:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_only_storekeeper_and_admin_can_open_write_pages(self):
        for user, expected in ((self.storekeeper, 200), (self.admin, 200),
                               (self.technologist, 403), (self.manager, 403)):
            self.login(user)
            for url in self.write_urls:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, expected)

    def test_other_roles_cannot_change_data_by_post(self):
        for user in (self.technologist, self.manager):
            self.login(user)
            response = self.client.post(
                reverse("warehouse:supplier_create"), {"name": "Hacker Ltd", "is_active": "on"}
            )
            self.assertEqual(response.status_code, 403)
            response = self.client.post(
                reverse("warehouse:supplier_delete", kwargs={"pk": self.supplier.pk})
            )
            self.assertEqual(response.status_code, 403)
            response = self.client.post(
                reverse("warehouse:receipt_create"),
                {"material": self.material.pk, "supplier": self.supplier.pk, "quantity": "100",
                 "price_per_unit": "1", "exchange_rate": "12600",
                 "received_at": timezone.localdate().isoformat()},
            )
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Supplier.objects.filter(name="Hacker Ltd").exists())
        self.assertTrue(Supplier.objects.filter(pk=self.supplier.pk).exists())
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("6"))

    def test_buttons_are_shown_only_to_those_who_can_use_them(self):
        url = reverse("warehouse:material_list")
        self.login(self.manager)
        self.assertNotContains(self.client.get(url), "Добавить сырьё")
        self.login(self.storekeeper)
        self.assertContains(self.client.get(url), "Добавить сырьё")
        self.login(self.admin)
        self.assertContains(self.client.get(url), "Добавить сырьё")

    def test_menu_contains_all_warehouse_pages(self):
        self.login(self.manager)
        response = self.client.get(reverse("sales:dashboard"))
        for title in ("Сырьё", "Поставщики", "Поступления", "Заканчивается", "Истекает срок годности"):
            self.assertContains(response, title)


# ---------------------------------------------------------------------------
# Suppliers
# ---------------------------------------------------------------------------
class SupplierViewTests(WarehouseTestCase):
    def setUp(self):
        self.login(self.storekeeper)

    def test_create(self):
        response = self.client.post(
            reverse("warehouse:supplier_create"),
            {"name": "BioVita", "country": "Китай", "phone": "+86 21", "email": "a@b.example",
             "is_active": "on"},
        )
        supplier = Supplier.objects.get(name="BioVita")
        self.assertRedirects(response, supplier.get_absolute_url())
        self.assertTrue(supplier.is_active)

    def test_duplicate_name_shows_error(self):
        make_supplier("BioVita")
        response = self.client.post(
            reverse("warehouse:supplier_create"), {"name": "BioVita", "is_active": "on"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Supplier.objects.filter(name="BioVita").count(), 1)

    def test_update_and_deactivate(self):
        supplier = make_supplier("BioVita")
        response = self.client.post(
            reverse("warehouse:supplier_update", kwargs={"pk": supplier.pk}),
            {"name": "BioVita 2", "country": "Китай"},  # checkbox not sent = inactive
        )
        self.assertRedirects(response, supplier.get_absolute_url())
        supplier.refresh_from_db()
        self.assertEqual(supplier.name, "BioVita 2")
        self.assertFalse(supplier.is_active)

    def test_unused_supplier_can_be_deleted(self):
        supplier = make_supplier("Temp")
        response = self.client.post(reverse("warehouse:supplier_delete", kwargs={"pk": supplier.pk}))
        self.assertRedirects(response, reverse("warehouse:supplier_list"))
        self.assertFalse(Supplier.objects.filter(pk=supplier.pk).exists())

    def test_supplier_with_material_cannot_be_deleted(self):
        supplier = make_supplier("Used")
        make_material(supplier=supplier)
        response = self.client.post(
            reverse("warehouse:supplier_delete", kwargs={"pk": supplier.pk}), follow=True
        )
        self.assertTrue(Supplier.objects.filter(pk=supplier.pk).exists())
        self.assertContains(response, "Нельзя удалить поставщика")
        self.assertEqual(response.status_code, 200)

    def test_detail_shows_materials(self):
        supplier = make_supplier("Used")
        make_material("Магния цитрат", supplier)
        self.assertContains(self.client.get(supplier.get_absolute_url()), "Магния цитрат")

    def test_search_by_name(self):
        make_supplier("ChemPharma GmbH")
        make_supplier("Mineral Pro")
        response = self.client.get(reverse("warehouse:supplier_list"), {"q": "chempharma"})
        self.assertEqual([s.name for s in response.context["suppliers"]], ["ChemPharma GmbH"])


# ---------------------------------------------------------------------------
# Raw materials
# ---------------------------------------------------------------------------
class RawMaterialViewTests(WarehouseTestCase):
    def setUp(self):
        self.login(self.storekeeper)
        self.supplier = make_supplier("ChemPharma")

    def test_create_starts_with_zero_stock(self):
        response = self.client.post(
            reverse("warehouse:material_create"),
            {"name": "Магния цитрат", "unit": "kg", "min_quantity": "50", "supplier": self.supplier.pk},
        )
        material = RawMaterial.objects.get(name="Магния цитрат")
        self.assertRedirects(response, material.get_absolute_url())
        self.assertEqual(material.quantity_in_stock, D("0"))
        self.assertEqual(material.min_quantity, D("50"))

    def test_stock_cannot_be_set_through_the_form(self):
        material = make_material(supplier=self.supplier, stock="5")
        self.client.post(
            reverse("warehouse:material_update", kwargs={"pk": material.pk}),
            {"name": "Новое имя", "unit": "kg", "min_quantity": "1", "supplier": self.supplier.pk,
             "quantity_in_stock": "999"},
        )
        material.refresh_from_db()
        self.assertEqual(material.name, "Новое имя")
        self.assertEqual(material.quantity_in_stock, D("5"))  # untouched

    def test_unused_material_can_be_deleted(self):
        material = make_material(supplier=self.supplier)
        response = self.client.post(reverse("warehouse:material_delete", kwargs={"pk": material.pk}))
        self.assertRedirects(response, reverse("warehouse:material_list"))
        self.assertFalse(RawMaterial.objects.filter(pk=material.pk).exists())

    def test_material_with_receipt_cannot_be_deleted(self):
        material = make_material(supplier=self.supplier)
        receive_material(material=material, supplier=self.supplier, quantity=D("1"),
                         price_per_unit=D("1"), exchange_rate=D("12600"), received_by=self.storekeeper)
        response = self.client.post(
            reverse("warehouse:material_delete", kwargs={"pk": material.pk}), follow=True
        )
        self.assertTrue(RawMaterial.objects.filter(pk=material.pk).exists())
        self.assertContains(response, "Нельзя удалить это сырьё")

    def test_detail_page_shows_receipts_and_write_offs(self):
        material = make_material("Магния цитрат", self.supplier, stock="10")
        receive_material(material=material, supplier=self.supplier, quantity=D("4"),
                         price_per_unit=D("9.8"), exchange_rate=D("12600"), received_by=self.storekeeper)
        consume_materials([(material.pk, D("2"))], reference="production_batch:77")
        response = self.client.get(material.get_absolute_url())
        self.assertContains(response, "production_batch:77")
        self.assertContains(response, "$9,8000")

    # ----- list: search, filter, highlight, pagination ----------------------------
    def test_low_stock_row_is_highlighted_and_normal_row_is_not(self):
        make_material("Мало", self.supplier, stock="1", minimum="5")
        make_material("Достаточно", self.supplier, stock="50", minimum="5")
        html = self.client.get(reverse("warehouse:material_list")).content.decode()
        low_row = html[html.index("Мало</a>") - 200: html.index("Мало</a>")]
        ok_row = html[html.index("Достаточно</a>") - 200: html.index("Достаточно</a>")]
        self.assertIn("table-danger", low_row)
        self.assertNotIn("table-danger", ok_row)

    def test_search_by_name_ignores_case_in_cyrillic(self):
        make_material("Аскорбиновая кислота", self.supplier)
        make_material("Магния цитрат", self.supplier)
        for query in ("аскорб", "АСКОРБ", "Кислота"):
            with self.subTest(query=query):
                response = self.client.get(reverse("warehouse:material_list"), {"q": query})
                self.assertEqual(
                    [m.name for m in response.context["materials"]], ["Аскорбиновая кислота"]
                )

    def test_filter_by_supplier(self):
        other = make_supplier("Other")
        make_material("От первого", self.supplier)
        make_material("От второго", other)
        response = self.client.get(reverse("warehouse:material_list"), {"supplier": other.pk})
        self.assertEqual([m.name for m in response.context["materials"]], ["От второго"])

    def test_search_and_supplier_filter_work_together(self):
        other = make_supplier("Other")
        make_material("Магния цитрат", self.supplier)
        make_material("Магния оксид", other)
        response = self.client.get(
            reverse("warehouse:material_list"), {"q": "магния", "supplier": other.pk}
        )
        self.assertEqual([m.name for m in response.context["materials"]], ["Магния оксид"])

    def test_garbage_supplier_parameter_is_ignored(self):
        make_material("Один", self.supplier)
        response = self.client.get(reverse("warehouse:material_list"), {"supplier": "abc"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["materials"]), 1)

    def test_pagination_is_ten_per_page_and_keeps_the_search(self):
        for number in range(12):
            make_material(f"Витамин {number:02d}", self.supplier)
        url = reverse("warehouse:material_list")
        first = self.client.get(url, {"q": "витамин"})
        self.assertEqual(len(first.context["materials"]), 10)
        self.assertTrue(first.context["is_paginated"])
        self.assertContains(first, "q=%D0%B2%D0%B8%D1%82%D0%B0%D0%BC%D0%B8%D0%BD")  # q is kept in links
        second = self.client.get(url, {"q": "витамин", "page": 2})
        self.assertEqual(len(second.context["materials"]), 2)
        self.assertEqual(self.client.get(url, {"page": 99}).status_code, 404)

    def test_other_lists_are_paginated_by_ten_too(self):
        for number in range(11):
            make_supplier(f"Поставщик {number:02d}")
        response = self.client.get(reverse("warehouse:supplier_list"))
        self.assertEqual(len(response.context["suppliers"]), 10)


# ---------------------------------------------------------------------------
# Receipt list
# ---------------------------------------------------------------------------
class ReceiptListTests(WarehouseTestCase):
    def setUp(self):
        self.login(self.storekeeper)
        self.first_supplier = make_supplier("Первый")
        self.second_supplier = make_supplier("Второй")
        self.vitamin = make_material("Витамин C", self.first_supplier)
        self.zinc = make_material("Цинк", self.second_supplier)

        def receive(material, supplier):
            return receive_material(material=material, supplier=supplier, quantity=D("1"),
                                    price_per_unit=D("1"), exchange_rate=D("12600"),
                                    received_by=self.storekeeper)

        receive(self.vitamin, self.first_supplier)
        receive(self.zinc, self.second_supplier)
        self.receive = receive

    def test_filter_by_material_name_and_supplier(self):
        url = reverse("warehouse:receipt_list")
        by_name = self.client.get(url, {"q": "цинк"})
        self.assertEqual([r.material.name for r in by_name.context["receipts"]], ["Цинк"])
        by_supplier = self.client.get(url, {"supplier": self.first_supplier.pk})
        self.assertEqual([r.material.name for r in by_supplier.context["receipts"]], ["Витамин C"])

    def test_pagination(self):
        for _ in range(10):
            self.receive(self.vitamin, self.first_supplier)
        response = self.client.get(reverse("warehouse:receipt_list"))
        self.assertEqual(len(response.context["receipts"]), 10)
        self.assertEqual(len(self.client.get(reverse("warehouse:receipt_list"), {"page": 2}).context["receipts"]), 2)


# ---------------------------------------------------------------------------
# Low stock and expiring receipts
# ---------------------------------------------------------------------------
class LowStockTests(WarehouseTestCase):
    def test_selector_uses_strict_comparison(self):
        make_material("Ниже", stock="9.999", minimum="10")
        make_material("Равно", stock="10", minimum="10")
        make_material("Выше", stock="11", minimum="10")
        make_material("Без минимума", stock="0", minimum="0")
        self.assertEqual([m.name for m in selectors.low_stock_materials()], ["Ниже"])
        self.assertEqual(selectors.low_stock_count(), 1)

    def test_page_lists_only_low_materials(self):
        make_material("Заканчивается тут", stock="1", minimum="5")
        make_material("Всё хорошо", stock="50", minimum="5")
        self.login(self.manager)
        response = self.client.get(reverse("warehouse:low_stock"))
        self.assertContains(response, "Заканчивается тут")
        self.assertNotContains(response, "Всё хорошо")

    def test_page_when_nothing_is_low(self):
        make_material("Всё хорошо", stock="50", minimum="5")
        self.login(self.manager)
        self.assertContains(self.client.get(reverse("warehouse:low_stock")), "сырья ниже минимума нет")

    def test_receipt_removes_material_from_the_low_stock_page(self):
        material = make_material("Мало", stock="1", minimum="5")
        self.assertEqual(selectors.low_stock_count(), 1)
        receive_material(material=material, supplier=material.supplier, quantity=D("10"),
                         price_per_unit=D("1"), exchange_rate=D("12600"), received_by=self.storekeeper)
        self.assertEqual(selectors.low_stock_count(), 0)


class ExpiringReceiptsTests(WarehouseTestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.material = make_material(stock="0")

    def receipt(self, expiry_in_days):
        expiry = None if expiry_in_days is None else self.today + timedelta(days=expiry_in_days)
        return receive_material(
            material=self.material, supplier=self.material.supplier, quantity=D("1"),
            price_per_unit=D("1"), exchange_rate=D("12600"), received_by=self.storekeeper,
            received_at=self.today - timedelta(days=400), expiry_date=expiry,
        )

    def test_window_is_today_through_thirty_days_inclusive(self):
        yesterday = self.receipt(-1)
        today = self.receipt(0)
        day_30 = self.receipt(30)
        day_31 = self.receipt(31)
        no_expiry = self.receipt(None)
        found = set(selectors.expiring_receipts().values_list("pk", flat=True))
        self.assertEqual(found, {today.pk, day_30.pk})
        for excluded in (yesterday, day_31, no_expiry):
            self.assertNotIn(excluded.pk, found)

    def test_results_are_sorted_by_expiry_date(self):
        late, soon = self.receipt(20), self.receipt(3)
        self.assertEqual([r.pk for r in selectors.expiring_receipts()], [soon.pk, late.pk])

    def test_custom_window_and_custom_today(self):
        receipt = self.receipt(10)
        self.assertEqual(selectors.expiring_receipts(days=5).count(), 0)
        self.assertEqual(selectors.expiring_receipts(days=10).count(), 1)
        self.assertEqual(
            selectors.expiring_receipts(days=1, today=self.today + timedelta(days=9)).get(), receipt
        )

    def test_page_shows_days_left(self):
        self.receipt(0)
        self.receipt(12)
        self.login(self.manager)
        response = self.client.get(reverse("warehouse:expiring"))
        self.assertContains(response, "сегодня")
        self.assertContains(response, "12 дн.")
        self.assertContains(response, "30 дней")

    def test_page_when_nothing_expires(self):
        self.receipt(200)
        self.login(self.manager)
        self.assertContains(self.client.get(reverse("warehouse:expiring")), "срок годности не истекает")


# ---------------------------------------------------------------------------
# seed_warehouse
# ---------------------------------------------------------------------------
class SeedWarehouseTests(WarehouseTestCase):
    def run_seed(self):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command("seed_warehouse", stdout=out)
        return out.getvalue()

    def test_creates_five_suppliers_fifteen_materials_and_receipts(self):
        self.run_seed()
        self.assertEqual(Supplier.objects.count(), 5)
        self.assertEqual(RawMaterial.objects.count(), 15)
        self.assertEqual(MaterialReceipt.objects.count(), 15)

    def test_material_names_match_the_canonical_list(self):
        from .seed_data import RAW_MATERIAL_NAMES

        self.run_seed()
        self.assertEqual(len(RAW_MATERIAL_NAMES), 15)
        self.assertEqual(set(RawMaterial.objects.values_list("name", flat=True)), set(RAW_MATERIAL_NAMES))

    def test_stock_is_enough_for_demo_batches(self):
        self.run_seed()
        for material in RawMaterial.objects.all():
            minimum_needed = D("5000") if material.unit == RawMaterial.Unit.PCS else D("100")
            with self.subTest(material=material.name):
                self.assertGreaterEqual(material.quantity_in_stock, minimum_needed)

    def test_demo_data_has_low_stock_and_expiring_examples(self):
        self.run_seed()
        self.assertGreaterEqual(selectors.low_stock_count(), 3)
        self.assertGreaterEqual(selectors.expiring_receipts().count(), 3)

    def test_second_run_creates_nothing_and_does_not_add_stock(self):
        self.run_seed()
        stock_before = dict(RawMaterial.objects.values_list("name", "quantity_in_stock"))
        output = self.run_seed()
        self.assertEqual(Supplier.objects.count(), 5)
        self.assertEqual(RawMaterial.objects.count(), 15)
        self.assertEqual(MaterialReceipt.objects.count(), 15)
        self.assertEqual(dict(RawMaterial.objects.values_list("name", "quantity_in_stock")), stock_before)
        self.assertIn("Поступления: создано 0", output)

    def test_receipts_are_made_by_the_demo_storekeeper_when_he_exists(self):
        # ``create_demo_users`` names him "storekeeper"; ``get_seed_user`` looks for that name.
        demo_storekeeper = User.objects.create_user("storekeeper", password=PASSWORD)
        self.run_seed()
        self.assertEqual(
            set(MaterialReceipt.objects.values_list("received_by__username", flat=True)),
            {demo_storekeeper.username},
        )

    def test_receipts_fall_back_to_the_superuser_without_demo_users(self):
        self.run_seed()
        self.assertEqual(
            set(MaterialReceipt.objects.values_list("received_by__username", flat=True)),
            {self.admin.username},
        )

    def test_receipts_have_dollar_prices_and_a_rate(self):
        self.run_seed()
        receipt = MaterialReceipt.objects.select_related("material").get(
            material__name="Аскорбиновая кислота (витамин C)"
        )
        self.assertEqual(receipt.price_per_unit, D("6.5000"))
        self.assertEqual(receipt.exchange_rate, D("12600.00"))


# ---------------------------------------------------------------------------
# Django Admin
# ---------------------------------------------------------------------------
class AdminTests(WarehouseTestCase):
    def setUp(self):
        self.login(self.admin)
        self.supplier = make_supplier("ChemPharma")
        self.material = make_material(supplier=self.supplier, stock="10")

    def test_all_models_are_registered_and_open(self):
        for name in ("supplier", "rawmaterial", "materialreceipt", "materialconsumption"):
            with self.subTest(model=name):
                self.assertEqual(
                    self.client.get(reverse(f"admin:warehouse_{name}_changelist")).status_code, 200
                )

    def test_admin_search_and_filters_do_not_crash(self):
        for name, query in (("supplier", "q=chem&is_active__exact=1"),
                            ("rawmaterial", f"q=аскорб&supplier__id__exact={self.supplier.pk}"),
                            ("materialreceipt", "q=аскорб")):
            with self.subTest(model=name):
                url = reverse(f"admin:warehouse_{name}_changelist") + "?" + query
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_stock_field_is_read_only_in_admin(self):
        response = self.client.get(reverse("admin:warehouse_rawmaterial_change", args=[self.material.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="quantity_in_stock"')

    def test_receipt_added_in_admin_increases_stock_through_the_service(self):
        response = self.client.post(
            reverse("admin:warehouse_materialreceipt_add"),
            {"material": self.material.pk, "supplier": self.supplier.pk, "quantity": "5",
             "price_per_unit": "2.5", "exchange_rate": "12600",
             "received_at": timezone.localdate().isoformat(), "expiry_date": ""},
        )
        self.assertEqual(response.status_code, 302)
        receipt = MaterialReceipt.objects.get()
        self.assertEqual(receipt.received_by, self.admin)
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantity_in_stock, D("15"))

    def test_receipts_cannot_be_deleted_or_changed_in_admin(self):
        receipt = receive_material(
            material=self.material, supplier=self.supplier, quantity=D("1"),
            price_per_unit=D("1"), exchange_rate=D("12600"), received_by=self.admin,
        )
        delete_url = reverse("admin:warehouse_materialreceipt_delete", args=[receipt.pk])
        self.assertEqual(self.client.get(delete_url).status_code, 403)
        self.client.post(
            reverse("admin:warehouse_materialreceipt_change", args=[receipt.pk]), {"quantity": "999"}
        )
        receipt.refresh_from_db()
        self.assertEqual(receipt.quantity, D("1"))

    def test_consumption_journal_is_read_only(self):
        consumption = consume_materials([(self.material.pk, D("1"))], reference="production_batch:1")
        self.assertEqual(self.client.get(reverse("admin:warehouse_materialconsumption_add")).status_code, 403)
        change = reverse("admin:warehouse_materialconsumption_change", args=[consumption.pk])
        self.assertEqual(self.client.get(change).status_code, 200)  # view only
        self.assertContains(self.client.get(change), "production_batch:1")
        self.assertEqual(
            self.client.get(reverse("admin:warehouse_materialconsumption_delete", args=[consumption.pk])).status_code,
            403,
        )
