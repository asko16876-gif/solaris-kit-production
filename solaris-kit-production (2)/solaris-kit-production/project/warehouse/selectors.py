"""
Read-only queries of the warehouse app (owner: Architect).

Other apps (for example, the Sales dashboard) use these functions instead of
repeating the conditions, so every page shows the same numbers.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import MaterialReceipt, RawMaterial


def low_stock_materials():
    """Raw materials whose stock is strictly below the minimum."""
    return (
        RawMaterial.objects.filter(quantity_in_stock__lt=F("min_quantity"))
        .select_related("supplier")
        .order_by("name")
    )


def low_stock_count():
    """Number of raw materials below the minimum stock."""
    return low_stock_materials().count()


def expiring_receipts(days=None, today=None):
    """
    Receipts whose expiry date falls within ``today <= expiry_date <= today + days``.

    ``days`` defaults to ``settings.EXPIRY_WARNING_DAYS`` (30); both borders are included.
    Receipts without an expiry date and already expired receipts are not returned.
    """
    if days is None:
        days = settings.EXPIRY_WARNING_DAYS
    if today is None:
        today = timezone.localdate()
    return (
        MaterialReceipt.objects.filter(
            expiry_date__gte=today, expiry_date__lte=today + timedelta(days=days)
        )
        .select_related("material", "supplier")
        .order_by("expiry_date", "id")
    )
