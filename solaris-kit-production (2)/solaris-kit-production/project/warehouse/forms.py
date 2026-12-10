"""
Forms of the warehouse app (owner: Architect).

The raw material forms have NO stock field: the stock changes only through receipts
and write-offs (AD-13). The receipt form is validated here, but saved by the service.
"""
from django import forms
from django.db.models import Q
from django.utils import timezone

from config.forms import BootstrapFormMixin

from .models import MaterialReceipt, RawMaterial, Supplier


def _date_input():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class SupplierForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "country", "phone", "email", "is_active"]


class RawMaterialForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = RawMaterial
        fields = ["name", "unit", "min_quantity", "supplier"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Inactive suppliers are not offered for new records (AD-26), but the current
        # supplier of an existing material stays selectable.
        condition = Q(is_active=True)
        if self.instance.pk and self.instance.supplier_id:
            condition |= Q(pk=self.instance.supplier_id)
        self.fields["supplier"].queryset = Supplier.objects.filter(condition)


class MaterialReceiptForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = MaterialReceipt
        fields = [
            "material",
            "supplier",
            "quantity",
            "price_per_unit",
            "exchange_rate",
            "received_at",
            "expiry_date",
        ]
        widgets = {
            "received_at": _date_input(),
            "expiry_date": _date_input(),
            "exchange_rate": forms.NumberInput(
                attrs={"placeholder": "Курс на сегодня", "step": "0.01"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["material"].queryset = RawMaterial.objects.order_by("name")
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
        if not self.is_bound:
            self.fields["received_at"].initial = timezone.localdate()

    # The database also guards these rules (CheckConstraint), but checking them here
    # puts the message next to the field instead of at the top of the page.
    def clean_quantity(self):
        value = self.cleaned_data["quantity"]
        if value <= 0:
            raise forms.ValidationError("Количество должно быть больше нуля.")
        return value

    def clean_price_per_unit(self):
        value = self.cleaned_data["price_per_unit"]
        if value < 0:
            raise forms.ValidationError("Цена не может быть отрицательной.")
        return value

    def clean_exchange_rate(self):
        value = self.cleaned_data["exchange_rate"]
        if value <= 0:
            raise forms.ValidationError("Курс должен быть больше нуля.")
        return value
