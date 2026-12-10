from django.shortcuts import render, redirect
from django.views.generic import ListView, DetailView, CreateView
from django.contrib.auth.mixins import LoginRequiredMixin
from config.roles import SalesManagerRequiredMixin
from .models import Client, Order
from .forms import ClientForm


class DashboardView(LoginRequiredMixin, ListView):
    template_name = "sales/dashboard.html"
    model = Order

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["orders_count"] = Order.objects.exclude(status=Order.Status.CANCELLED).count()
        return context


class ClientListView(LoginRequiredMixin, ListView):
    model = Client
    template_name = "sales/client_list.html"
    paginate_by = 10


class ClientCreateView(SalesManagerRequiredMixin, CreateView):
    model = Client
    form_class = ClientForm
    template_name = "sales/form_page.html"
    success_url = "/clients/"


class OrderDetailView(LoginRequiredMixin, DetailView):
    model = Order
    template_name = "sales/order_detail.html"