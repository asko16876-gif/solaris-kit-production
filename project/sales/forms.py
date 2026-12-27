from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory

from config.forms import BootstrapFormMixin
from production.selectors import sellable_batches

from .models import Client, Order, OrderItem


class ClientForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Client
        fields = ["name", "client_type", "contact_person", "phone", "address", "city"]


class OrderForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Order
        fields = ["client", "comment"]


class OrderItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = OrderItem
        fields = ["batch", "quantity"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = sellable_batches()
        if self.instance and self.instance.pk and self.instance.batch_id:
            qs = (qs | qs.model.objects.filter(pk=self.instance.batch_id)).distinct()
        self.fields["batch"].queryset = qs

    def clean(self):
        cleaned = super().clean()
        batch = cleaned.get("batch")
        quantity = cleaned.get("quantity")
        if batch and quantity and quantity > batch.packages_available:
            self.add_warning(
                f"Внимание: в партии {batch.batch_number} доступно {batch.packages_available} уп., "
                f"в заказе указано {quantity} уп. (проверка сработает при подтверждении)."
            )
        return cleaned

    def add_warning(self, message: str) -> None:
        warnings = getattr(self, "_stock_warnings", [])
        warnings.append(message)
        self._stock_warnings = warnings

    @property
    def stock_warnings(self) -> list[str]:
        return getattr(self, "_stock_warnings", [])

    def save(self, commit=True):
        instance = super().save(commit=False)
        if instance.batch_id:
            instance.price = instance.batch.product.price
        if commit:
            instance.save()
        return instance


class BaseOrderItemFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return

        seen_batches = set()
        active_items = 0
        for form in self.forms:
            if not hasattr(form, "cleaned_data"):
                continue
            if self.can_delete and self._should_delete_form(form):
                continue
            batch = form.cleaned_data.get("batch")
            quantity = form.cleaned_data.get("quantity")
            if not batch and not quantity:
                continue
            if batch:
                if batch.pk in seen_batches:
                    raise ValidationError(
                        f"Партия {batch.batch_number} добавлена в заказ более одного раза."
                    )
                seen_batches.add(batch.pk)
                active_items += 1

        if self.instance and self.instance.pk and self.instance.status != Order.Status.NEW:
            raise ValidationError("Изменять позиции можно только у заказа в статусе «новый».")


OrderItemFormSet = inlineformset_factory(
    Order,
    OrderItem,
    form=OrderItemForm,
    formset=BaseOrderItemFormSet,
    extra=1,
    can_delete=True,
)[cite: 2]