from django import forms
from config.forms import BootstrapFormMixin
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

    def init(self, *args, **kwargs):
        super().init(*args, **kwargs)
        from production.selectors import sellable_batches
        self.fields["batch"].queryset = sellable_batches()