"""
Django Admin of the warehouse app (owner: Architect).

Stock-changing data is protected here too: the stock field is read-only, receipts are
created through the service (so the stock grows) and cannot be edited or deleted, and
the write-off journal is read-only.
"""
from django.contrib import admin

from .models import (
    MaterialConsumption,
    MaterialConsumptionLine,
    MaterialReceipt,
    RawMaterial,
    Supplier,
)
from .services import receive_material


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "phone", "email", "is_active")
    list_filter = ("is_active", "country")
    search_fields = ("name", "country", "phone", "email")


@admin.register(RawMaterial)
class RawMaterialAdmin(admin.ModelAdmin):
    list_display = ("name", "unit", "quantity_in_stock", "min_quantity", "supplier", "low_stock")
    list_filter = ("supplier", "unit")
    search_fields = ("name", "supplier__name")
    readonly_fields = ("quantity_in_stock",)

    @admin.display(boolean=True, description="Ниже минимума")
    def low_stock(self, obj):
        return obj.is_low_stock


@admin.register(MaterialReceipt)
class MaterialReceiptAdmin(admin.ModelAdmin):
    list_display = (
        "material",
        "supplier",
        "quantity",
        "price_per_unit",
        "exchange_rate",
        "received_at",
        "expiry_date",
        "received_by",
    )
    list_filter = ("supplier", "material", "received_at", "expiry_date")
    search_fields = ("material__name", "supplier__name")
    date_hierarchy = "received_at"
    readonly_fields = ("received_by",)

    def has_change_permission(self, request, obj=None):
        return False  # receipts are immutable (AD-13)

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        """Create the receipt through the service, so the stock is increased too."""
        if change:
            return
        receipt = receive_material(
            material=obj.material,
            supplier=obj.supplier,
            quantity=obj.quantity,
            price_per_unit=obj.price_per_unit,
            exchange_rate=obj.exchange_rate,
            received_by=request.user,
            received_at=obj.received_at,
            expiry_date=obj.expiry_date,
        )
        # Let the admin continue (history entry, redirect) with the saved record.
        obj.pk = receipt.pk
        obj.received_by = request.user
        obj._state.adding = False
        obj._state.db = receipt._state.db


class MaterialConsumptionLineInline(admin.TabularInline):
    model = MaterialConsumptionLine
    extra = 0
    can_delete = False
    readonly_fields = ("material", "quantity")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(MaterialConsumption)
class MaterialConsumptionAdmin(admin.ModelAdmin):
    list_display = ("reference", "created_at")
    search_fields = ("reference",)
    readonly_fields = ("reference", "created_at")
    inlines = [MaterialConsumptionLineInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
