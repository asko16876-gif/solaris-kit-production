"""
Models of the warehouse app (owner: Architect).

Specification: docs/INTEGRATION_CONTRACTS.md, section 3.1.
Stock quantities are changed ONLY by warehouse/services.py (see AD-13 in
docs/ARCHITECTURAL_DECISIONS.md), never by saving RawMaterial directly.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


class Supplier(models.Model):
    """A company that supplies raw materials."""

    name = models.CharField("Название", max_length=200, unique=True)
    country = models.CharField("Страна", max_length=100, blank=True)
    phone = models.CharField("Телефон", max_length=50, blank=True)
    email = models.EmailField("Email", blank=True)
    is_active = models.BooleanField(
        "Активен",
        default=True,
        help_text="Неактивные поставщики не предлагаются при создании новых записей.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Поставщик"
        verbose_name_plural = "Поставщики"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("warehouse:supplier_detail", kwargs={"pk": self.pk})


class RawMaterial(models.Model):
    """A raw material kept in stock (for example, ascorbic acid)."""

    class Unit(models.TextChoices):
        KG = "kg", "кг"
        G = "g", "г"
        L = "l", "л"
        PCS = "pcs", "шт"

    name = models.CharField("Название", max_length=200, unique=True)
    unit = models.CharField("Единица измерения", max_length=10, choices=Unit.choices)
    quantity_in_stock = models.DecimalField(
        "Остаток на складе",
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        help_text="Меняется только поступлениями и списанием в производстве.",
    )
    min_quantity = models.DecimalField(
        "Минимальный остаток",
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        help_text="Если остаток меньше этого значения, сырьё считается заканчивающимся.",
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="raw_materials",
        verbose_name="Основной поставщик",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Сырьё"
        verbose_name_plural = "Сырьё"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_in_stock__gte=0),
                name="rawmaterial_stock_gte_0",
                violation_error_message="Остаток не может быть отрицательным.",
            ),
            models.CheckConstraint(
                condition=Q(min_quantity__gte=0),
                name="rawmaterial_min_gte_0",
                violation_error_message="Минимальный остаток не может быть отрицательным.",
            ),
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("warehouse:material_detail", kwargs={"pk": self.pk})

    @property
    def is_low_stock(self):
        """Strictly less than the minimum, as required by the specification."""
        return self.quantity_in_stock < self.min_quantity

    @property
    def shortfall(self):
        """How much is missing to reach the minimum stock (zero when the stock is enough)."""
        return max(self.min_quantity - self.quantity_in_stock, Decimal("0"))


CENT = Decimal("0.01")
WHOLE = Decimal("1")


class MaterialReceipt(models.Model):
    """
    A delivery of raw material to the warehouse.

    The purchase price is in US dollars (AD-12); ``exchange_rate`` is the number of
    sums for 1 USD on the day of delivery and is typed in by hand for every receipt.
    Receipts are created only by ``warehouse.services.receive_material`` and are
    immutable afterwards (AD-13), otherwise the stock would stop matching the history.
    """

    material = models.ForeignKey(
        RawMaterial,
        on_delete=models.PROTECT,
        related_name="receipts",
        verbose_name="Сырьё",
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="receipts",
        verbose_name="Поставщик",
    )
    quantity = models.DecimalField("Количество", max_digits=12, decimal_places=3)
    price_per_unit = models.DecimalField(
        "Цена за единицу, USD", max_digits=14, decimal_places=4
    )
    exchange_rate = models.DecimalField(
        "Курс, сум за 1 USD",
        max_digits=12,
        decimal_places=2,
        help_text="Актуальный курс на день поступления.",
    )
    received_at = models.DateField("Дата поступления", default=timezone.localdate)
    expiry_date = models.DateField("Срок годности до", null=True, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="material_receipts",
        verbose_name="Принял",
    )

    class Meta:
        ordering = ["-received_at", "-id"]
        verbose_name = "Поступление сырья"
        verbose_name_plural = "Поступления сырья"
        indexes = [models.Index(fields=["expiry_date"], name="receipt_expiry_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="receipt_quantity_gt_0",
                violation_error_message="Количество должно быть больше нуля.",
            ),
            models.CheckConstraint(
                condition=Q(price_per_unit__gte=0),
                name="receipt_price_gte_0",
                violation_error_message="Цена не может быть отрицательной.",
            ),
            models.CheckConstraint(
                condition=Q(exchange_rate__gt=0),
                name="receipt_rate_gt_0",
                violation_error_message="Курс должен быть больше нуля.",
            ),
        ]

    def __str__(self):
        return f"{self.material} — {self.quantity} ({self.received_at:%d.%m.%Y})"

    def get_absolute_url(self):
        return reverse("warehouse:receipt_detail", kwargs={"pk": self.pk})

    def clean(self):
        super().clean()
        if self.expiry_date and self.received_at and self.expiry_date < self.received_at:
            raise ValidationError(
                {"expiry_date": "Срок годности не может быть раньше даты поступления."}
            )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Поступление нельзя изменить после создания.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Поступление нельзя удалить: остаток склада уже учтён.")

    @property
    def total_usd(self):
        return (self.quantity * self.price_per_unit).quantize(CENT, rounding=ROUND_HALF_UP)

    @property
    def price_per_unit_uzs(self):
        return (self.price_per_unit * self.exchange_rate).quantize(CENT, rounding=ROUND_HALF_UP)

    @property
    def total_uzs(self):
        """Total in whole sums, calculated from unrounded numbers to avoid compounding errors."""
        return (self.quantity * self.price_per_unit * self.exchange_rate).quantize(
            WHOLE, rounding=ROUND_HALF_UP
        )

    @property
    def days_until_expiry(self):
        if self.expiry_date is None:
            return None
        return (self.expiry_date - timezone.localdate()).days


class MaterialConsumption(models.Model):
    """
    One write-off operation (for example, "start of production batch #12").

    ``reference`` is unique, so the same operation can never be written off twice
    (AD-06). The rows are created only by ``warehouse.services.consume_materials``.
    """

    reference = models.CharField("Идентификатор операции", max_length=100, unique=True)
    created_at = models.DateTimeField("Создано", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Списание сырья"
        verbose_name_plural = "Списания сырья"

    def __str__(self):
        return self.reference


class MaterialConsumptionLine(models.Model):
    """How much of one material was written off by a consumption operation."""

    consumption = models.ForeignKey(
        MaterialConsumption,
        on_delete=models.CASCADE,
        related_name="lines",
        verbose_name="Операция",
    )
    material = models.ForeignKey(
        RawMaterial,
        on_delete=models.PROTECT,
        related_name="consumption_lines",
        verbose_name="Сырьё",
    )
    quantity = models.DecimalField("Количество", max_digits=12, decimal_places=3)

    class Meta:
        ordering = ["consumption_id", "material_id"]
        verbose_name = "Строка списания"
        verbose_name_plural = "Строки списания"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="consumptionline_quantity_gt_0",
                violation_error_message="Количество должно быть больше нуля.",
            ),
        ]

    def __str__(self):
        return f"{self.material}: {self.quantity}"
