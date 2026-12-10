"""
Views of the warehouse app (owner: Architect).

Every page requires login (LoginRequiredMiddleware). Anyone who is logged in may
READ; only the Storekeeper and the Administrator may create, change or delete
(``StorekeeperRequiredMixin``). All business operations are done by services.py.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.messages.views import SuccessMessageMixin
from django.db.models import ProtectedError
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    UpdateView,
)

from config.roles import StorekeeperRequiredMixin

from . import selectors
from .forms import MaterialReceiptForm, RawMaterialForm, SupplierForm
from .models import MaterialReceipt, RawMaterial, Supplier
from .services import WarehouseServiceError, receive_material

FORM_TEMPLATE = "warehouse/form_page.html"
DELETE_TEMPLATE = "confirm_delete.html"
DETAIL_ROWS = 10  # how many related rows a detail page shows


class FormPageMixin:
    """Gives the shared form page its title, button text and the "Cancel" link."""

    page_title = ""
    submit_label = "Сохранить"

    def get_cancel_url(self):
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            page_title=self.page_title,
            submit_label=self.submit_label,
            cancel_url=self.get_cancel_url(),
        )
        return context


class ProtectedDeleteView(StorekeeperRequiredMixin, DeleteView):
    """
    Delete with a friendly message when related records exist.

    Related records are protected in the database (on_delete=PROTECT), so a supplier or
    a raw material that is already used cannot disappear from the history (AD-16).
    """

    template_name = DELETE_TEMPLATE
    success_message = ""
    protected_message = ""
    warning_text = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            object_title=str(self.object),
            cancel_url=self.object.get_absolute_url(),
            warning_text=self.warning_text,
        )
        return context

    def form_valid(self, form):
        success_url = self.get_success_url()
        try:
            self.object.delete()
        except ProtectedError:
            messages.error(self.request, self.protected_message)
            return redirect(self.object.get_absolute_url())
        messages.success(self.request, self.success_message)
        return HttpResponseRedirect(success_url)


# ---------------------------------------------------------------------------
# Raw materials
# ---------------------------------------------------------------------------
class RawMaterialListView(ListView):
    template_name = "warehouse/material_list.html"
    context_object_name = "materials"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        queryset = RawMaterial.objects.select_related("supplier")
        search = self.request.GET.get("q", "").strip()
        if search:
            queryset = queryset.filter(name__icontains=search)
        supplier = self.request.GET.get("supplier", "")
        if supplier.isdigit():
            queryset = queryset.filter(supplier_id=int(supplier))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["suppliers"] = Supplier.objects.order_by("name")
        context["search"] = self.request.GET.get("q", "").strip()
        context["selected_supplier"] = self.request.GET.get("supplier", "")
        return context


class RawMaterialDetailView(DetailView):
    model = RawMaterial
    template_name = "warehouse/material_detail.html"
    context_object_name = "material"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        material = self.object
        context["receipts"] = material.receipts.select_related("supplier")[:DETAIL_ROWS]
        context["consumption_lines"] = material.consumption_lines.select_related(
            "consumption"
        ).order_by("-consumption__created_at", "-id")[:DETAIL_ROWS]
        return context


class RawMaterialCreateView(
    StorekeeperRequiredMixin, FormPageMixin, SuccessMessageMixin, CreateView
):
    model = RawMaterial
    form_class = RawMaterialForm
    template_name = FORM_TEMPLATE
    page_title = "Новое сырьё"
    success_message = "Сырьё «%(name)s» добавлено. Остаток появится после первого поступления."

    def get_cancel_url(self):
        return reverse("warehouse:material_list")


class RawMaterialUpdateView(
    StorekeeperRequiredMixin, FormPageMixin, SuccessMessageMixin, UpdateView
):
    model = RawMaterial
    form_class = RawMaterialForm
    template_name = FORM_TEMPLATE
    success_message = "Сырьё «%(name)s» сохранено."

    @property
    def page_title(self):
        return f"Редактирование: {self.object}"

    def get_cancel_url(self):
        return self.object.get_absolute_url()


class RawMaterialDeleteView(ProtectedDeleteView):
    model = RawMaterial
    success_url = reverse_lazy("warehouse:material_list")
    success_message = "Сырьё удалено."
    protected_message = (
        "Нельзя удалить это сырьё: по нему есть поступления, списания или оно входит в рецептуру."
    )
    warning_text = "Удалить можно только сырьё, которое ещё нигде не использовалось."


# ---------------------------------------------------------------------------
# Suppliers
# ---------------------------------------------------------------------------
class SupplierListView(ListView):
    template_name = "warehouse/supplier_list.html"
    context_object_name = "suppliers"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        queryset = Supplier.objects.all()
        search = self.request.GET.get("q", "").strip()
        if search:
            queryset = queryset.filter(name__icontains=search)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search"] = self.request.GET.get("q", "").strip()
        return context


class SupplierDetailView(DetailView):
    model = Supplier
    template_name = "warehouse/supplier_detail.html"
    context_object_name = "supplier"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        supplier = self.object
        context["materials"] = supplier.raw_materials.all()[:DETAIL_ROWS]
        context["materials_total"] = supplier.raw_materials.count()
        context["receipts"] = supplier.receipts.select_related("material")[:DETAIL_ROWS]
        return context


class SupplierCreateView(
    StorekeeperRequiredMixin, FormPageMixin, SuccessMessageMixin, CreateView
):
    model = Supplier
    form_class = SupplierForm
    template_name = FORM_TEMPLATE
    page_title = "Новый поставщик"
    success_message = "Поставщик «%(name)s» добавлен."

    def get_cancel_url(self):
        return reverse("warehouse:supplier_list")


class SupplierUpdateView(
    StorekeeperRequiredMixin, FormPageMixin, SuccessMessageMixin, UpdateView
):
    model = Supplier
    form_class = SupplierForm
    template_name = FORM_TEMPLATE
    success_message = "Поставщик «%(name)s» сохранён."

    @property
    def page_title(self):
        return f"Редактирование: {self.object}"

    def get_cancel_url(self):
        return self.object.get_absolute_url()


class SupplierDeleteView(ProtectedDeleteView):
    model = Supplier
    success_url = reverse_lazy("warehouse:supplier_list")
    success_message = "Поставщик удалён."
    protected_message = (
        "Нельзя удалить поставщика: с ним связано сырьё или поступления. "
        "Снимите галочку «Активен», и он перестанет предлагаться в новых записях."
    )
    warning_text = "Удалить можно только поставщика без сырья и поступлений."


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------
class ReceiptListView(ListView):
    template_name = "warehouse/receipt_list.html"
    context_object_name = "receipts"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        queryset = MaterialReceipt.objects.select_related("material", "supplier", "received_by")
        search = self.request.GET.get("q", "").strip()
        if search:
            queryset = queryset.filter(material__name__icontains=search)
        supplier = self.request.GET.get("supplier", "")
        if supplier.isdigit():
            queryset = queryset.filter(supplier_id=int(supplier))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["suppliers"] = Supplier.objects.order_by("name")
        context["search"] = self.request.GET.get("q", "").strip()
        context["selected_supplier"] = self.request.GET.get("supplier", "")
        return context


class ReceiptDetailView(DetailView):
    model = MaterialReceipt
    template_name = "warehouse/receipt_detail.html"
    context_object_name = "receipt"

    def get_queryset(self):
        return MaterialReceipt.objects.select_related("material", "supplier", "received_by")


class ReceiptCreateView(StorekeeperRequiredMixin, FormPageMixin, FormView):
    """Register a delivery. The stock is increased by ``receive_material``."""

    form_class = MaterialReceiptForm
    template_name = FORM_TEMPLATE
    page_title = "Новое поступление сырья"
    submit_label = "Принять на склад"

    def get_cancel_url(self):
        return reverse("warehouse:receipt_list")

    def get_initial(self):
        initial = super().get_initial()
        initial["received_at"] = timezone.localdate()
        # A link from the raw material page preselects the material and its supplier.
        material_id = self.request.GET.get("material", "")
        if material_id.isdigit():
            material = RawMaterial.objects.select_related("supplier").filter(pk=int(material_id)).first()
            if material is not None:
                initial["material"] = material
                if material.supplier.is_active:
                    initial["supplier"] = material.supplier
        return initial

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            receipt = receive_material(
                material=data["material"],
                supplier=data["supplier"],
                quantity=data["quantity"],
                price_per_unit=data["price_per_unit"],
                exchange_rate=data["exchange_rate"],
                received_by=self.request.user,
                received_at=data["received_at"],
                expiry_date=data["expiry_date"],
            )
        except WarehouseServiceError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Поступление принято: «{receipt.material}», остаток увеличен.",
        )
        return redirect(receipt)


# ---------------------------------------------------------------------------
# Reports: low stock and expiring receipts
# ---------------------------------------------------------------------------
class LowStockListView(ListView):
    """Raw materials whose stock is below the minimum ("Заканчивается")."""

    template_name = "warehouse/low_stock.html"
    context_object_name = "materials"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        return selectors.low_stock_materials()


class ExpiringReceiptListView(ListView):
    """Receipts that expire within the next 30 days ("Истекает срок годности")."""

    template_name = "warehouse/expiring.html"
    context_object_name = "receipts"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        return selectors.expiring_receipts()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["warning_days"] = settings.EXPIRY_WARNING_DAYS
        return context
