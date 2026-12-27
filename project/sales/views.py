
# sales/views.py
from django.conf import settings
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, TemplateView

from config.roles import SalesManagerRequiredMixin

from .forms import ClientForm
from .models import Client, Order


class DashboardView(TemplateView):
    template_name = "sales/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["orders_count"] = Order.objects.exclude(status=Order.Status.CANCELLED).count()
        return context


class ClientListView(ListView):
    model = Client
    template_name = "sales/client_list.html"
    paginate_by = settings.PAGINATE_BY

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        client_type = self.request.GET.get("type", "").strip()
        city = self.request.GET.get("city", "").strip()
        if q:
            qs = qs.filter(name__icontains=q)
        if client_type:
            qs = qs.filter(client_type=client_type)
        if city:
            qs = qs.filter(city__icontains=city)
        return qs


class ClientCreateView(SalesManagerRequiredMixin, CreateView):
    model = Client
    form_class = ClientForm
    template_name = "sales/form_page.html"
    success_url = reverse_lazy("sales:client_list")


class OrderDetailView(DetailView):
    model = Order
    template_name = "sales/order_detail.html"