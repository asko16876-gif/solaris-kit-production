# sales/urls.py
from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("clients/", views.ClientListView.as_view(), name="client_list"),
    path("clients/new/", views.ClientCreateView.as_view(), name="client_create"),
    path("clients/<int:pk>/", views.ClientListView.as_view(), name="client_detail"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order_detail"),
]