"""
Warehouse services (owner: Architect).

This module is the ONLY place that changes ``RawMaterial.quantity_in_stock``.
Other apps (production) call these functions and never write to the stock directly.
The exact contract (argument formats, errors, messages) is in
docs/INTEGRATION_CONTRACTS.md, section 4.

Every error is a subclass of ``WarehouseServiceError`` and ``str(error)`` is a
ready Russian message that can be shown to the user as it is.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    MaterialConsumption,
    MaterialConsumptionLine,
    MaterialReceipt,
    RawMaterial,
)

QUANTITY_PLACES = 3
QUANTITY_MAX_DIGITS = 12
PRICE_PLACES = 4
PRICE_MAX_DIGITS = 14
RATE_PLACES = 2
RATE_MAX_DIGITS = 12


class WarehouseServiceError(Exception):
    """Base class of all warehouse service errors."""


class InvalidReceiptError(WarehouseServiceError):
    """The data of a material receipt is not valid."""


def format_quantity(value):
    """Format a quantity for messages: 12.500 -> '12,5', 3.000 -> '3'."""
    return format(Decimal(value).normalize(), "f").replace(".", ",")


def _clean_decimal(value, *, label, places, max_digits, error, allow_zero):
    """
    Accept only a real, finite ``Decimal`` with an allowed number of decimal places.

    ``float`` and ``str`` are rejected on purpose: money and quantities must never
    pass through binary floating point.
    """
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise error(f"{label}: ожидается число типа Decimal.")
    if not value.is_finite():
        raise error(f"{label}: некорректное число.")
    if value < 0 or (value == 0 and not allow_zero):
        condition = "неотрицательным" if allow_zero else "больше нуля"
        raise error(f"{label}: значение должно быть {condition}.")
    try:
        quantized = value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        raise error(f"{label}: слишком большое значение.") from None
    if quantized != value:
        raise error(f"{label}: не более {places} знаков после запятой.")
    if len(quantized.as_tuple().digits) > max_digits:
        raise error(f"{label}: слишком большое значение.")
    return quantized


def receive_material(
    *,
    material,
    supplier,
    quantity,
    price_per_unit,
    exchange_rate,
    received_by,
    received_at=None,
    expiry_date=None,
):
    """
    Register a delivery and increase the stock, atomically.

    ``price_per_unit`` is in US dollars, ``exchange_rate`` is sums per 1 USD (AD-12).
    The raw material row is locked while the stock is changed, so two simultaneous
    deliveries cannot overwrite each other. Returns the created ``MaterialReceipt``.
    """
    quantity = _clean_decimal(
        quantity,
        label="Количество",
        places=QUANTITY_PLACES,
        max_digits=QUANTITY_MAX_DIGITS,
        error=InvalidReceiptError,
        allow_zero=False,
    )
    price_per_unit = _clean_decimal(
        price_per_unit,
        label="Цена за единицу (USD)",
        places=PRICE_PLACES,
        max_digits=PRICE_MAX_DIGITS,
        error=InvalidReceiptError,
        allow_zero=True,
    )
    exchange_rate = _clean_decimal(
        exchange_rate,
        label="Курс",
        places=RATE_PLACES,
        max_digits=RATE_MAX_DIGITS,
        error=InvalidReceiptError,
        allow_zero=False,
    )
    received_at = received_at or timezone.localdate()
    if expiry_date is not None and expiry_date < received_at:
        raise InvalidReceiptError("Срок годности не может быть раньше даты поступления.")

    with transaction.atomic():
        try:
            locked = RawMaterial.objects.select_for_update().get(pk=material.pk)
        except RawMaterial.DoesNotExist:
            raise InvalidReceiptError("Сырьё не найдено.") from None
        receipt = MaterialReceipt.objects.create(
            material=locked,
            supplier=supplier,
            quantity=quantity,
            price_per_unit=price_per_unit,
            exchange_rate=exchange_rate,
            received_at=received_at,
            expiry_date=expiry_date,
            received_by=received_by,
        )
        locked.quantity_in_stock = locked.quantity_in_stock + quantity
        locked.save(update_fields=["quantity_in_stock"])

    # Keep the instance held by the caller up to date.
    material.quantity_in_stock = locked.quantity_in_stock
    return receipt


# ---------------------------------------------------------------------------
# Write-off of raw materials
# ---------------------------------------------------------------------------
class InvalidRequirementError(WarehouseServiceError):
    """The list of required materials is malformed (empty, wrong types, unknown material...)."""


@dataclass(frozen=True)
class Shortage:
    """One material that is not enough for the requested operation."""

    material_id: int
    material_name: str
    unit: str
    required: Decimal
    available: Decimal


class InsufficientStockError(WarehouseServiceError):
    """Not enough stock for at least one material. ``shortages`` lists all of them."""

    def __init__(self, shortages):
        self.shortages = list(shortages)
        parts = [
            f"«{item.material_name}» — нужно {format_quantity(item.required)} {item.unit}, "
            f"на складе {format_quantity(item.available)} {item.unit}"
            for item in self.shortages
        ]
        super().__init__("Недостаточно сырья: " + "; ".join(parts))


class DuplicateConsumptionError(WarehouseServiceError):
    """An operation with this reference has already been written off."""

    def __init__(self, reference):
        self.reference = reference
        super().__init__(f"Операция списания «{reference}» уже выполнена.")


def _normalize_requirements(requirements):
    """
    Turn ``[(material_id, Decimal quantity), ...]`` into ``{material_id: total}``.

    Duplicated materials are summed; the result is sorted by id, which gives
    every operation the same order of row locks (protection against deadlocks).
    """
    try:
        items = list(requirements)
    except TypeError:
        raise InvalidRequirementError(
            "Список сырья должен быть набором пар (id сырья, количество)."
        ) from None
    if not items:
        raise InvalidRequirementError("Список сырья для списания пуст.")

    needs = {}
    for item in items:
        try:
            material_id, quantity = item
        except (TypeError, ValueError):
            raise InvalidRequirementError(
                "Каждая позиция должна быть парой (id сырья, количество)."
            ) from None
        if isinstance(material_id, bool) or not isinstance(material_id, int):
            raise InvalidRequirementError("Идентификатор сырья должен быть целым числом.")
        quantity = _clean_decimal(
            quantity,
            label=f"Количество (сырьё №{material_id})",
            places=QUANTITY_PLACES,
            max_digits=QUANTITY_MAX_DIGITS,
            error=InvalidRequirementError,
            allow_zero=False,
        )
        needs[material_id] = needs.get(material_id, Decimal("0")) + quantity
    return dict(sorted(needs.items()))


def _load_materials(material_ids, *, lock):
    """Load the materials by id (optionally locking the rows) and make sure all exist."""
    queryset = RawMaterial.objects.filter(pk__in=material_ids).order_by("pk")
    if lock:
        queryset = queryset.select_for_update()
    materials = {material.pk: material for material in queryset}
    missing = sorted(set(material_ids) - set(materials))
    if missing:
        numbers = ", ".join(f"№{number}" for number in missing)
        raise InvalidRequirementError(f"Сырьё не найдено: {numbers}.")
    return materials


def _find_shortages(needs, materials):
    shortages = []
    for material_id, required in needs.items():
        material = materials[material_id]
        if material.quantity_in_stock < required:
            shortages.append(
                Shortage(
                    material_id=material_id,
                    material_name=material.name,
                    unit=material.get_unit_display(),
                    required=required,
                    available=material.quantity_in_stock,
                )
            )
    return shortages


def check_materials_available(requirements):
    """
    Read-only check, no locks and no writes: returns the list of ``Shortage``.

    An empty list means "there is enough of everything". Use it for early hints in
    forms; the final decision is always made by ``consume_materials``.
    """
    needs = _normalize_requirements(requirements)
    materials = _load_materials(list(needs), lock=False)
    return _find_shortages(needs, materials)


def consume_materials(requirements, reference):
    """
    Write off several materials in ONE atomic operation.

    * all rows are locked with ``select_for_update`` in the order of their ids;
    * if at least one material is not enough, ``InsufficientStockError`` is raised
      and NOTHING is changed (no partial write-off);
    * ``reference`` identifies the operation; a second call with the same reference
      raises ``DuplicateConsumptionError`` and changes nothing;
    * on success the stock is decreased and a ``MaterialConsumption`` journal entry
      with one line per material is created and returned.

    Call it inside the caller's own ``transaction.atomic()`` when the write-off must
    be committed together with other changes (for example, the batch status).
    """
    if not isinstance(reference, str) or not reference.strip():
        raise InvalidRequirementError("Не указан идентификатор операции списания.")
    reference = reference.strip()
    needs = _normalize_requirements(requirements)

    with transaction.atomic():
        materials = _load_materials(list(needs), lock=True)

        try:
            with transaction.atomic():
                consumption = MaterialConsumption.objects.create(reference=reference)
        except IntegrityError:
            raise DuplicateConsumptionError(reference) from None

        shortages = _find_shortages(needs, materials)
        if shortages:
            # Leaving the outer atomic block with an exception rolls back the journal entry too.
            raise InsufficientStockError(shortages)

        lines = []
        for material_id, required in needs.items():
            material = materials[material_id]
            material.quantity_in_stock = material.quantity_in_stock - required
            material.save(update_fields=["quantity_in_stock"])
            lines.append(
                MaterialConsumptionLine(
                    consumption=consumption, material=material, quantity=required
                )
            )
        MaterialConsumptionLine.objects.bulk_create(lines)
    return consumption
