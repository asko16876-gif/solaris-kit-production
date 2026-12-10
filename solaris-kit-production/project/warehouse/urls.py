"""
URLs of the warehouse app, mounted at /warehouse/ (owner: Architect).

Route names required by docs/INTEGRATION_CONTRACTS.md: ``material_list``, ``material_detail``.
"""
from django.urls import path

from . import views

app_name = "warehouse"

urlpatterns = [
    path("", views.RawMaterialListView.as_view(), name="material_list"),
    path("materials/new/", views.RawMaterialCreateView.as_view(), name="material_create"),
    path("materials/<int:pk>/", views.RawMaterialDetailView.as_view(), name="material_detail"),
    path("materials/<int:pk>/edit/", views.RawMaterialUpdateView.as_view(), name="material_update"),
    path("materials/<int:pk>/delete/", views.RawMaterialDeleteView.as_view(), name="material_delete"),
]

urlpatterns += [
    path("suppliers/", views.SupplierListView.as_view(), name="supplier_list"),
    path("suppliers/new/", views.SupplierCreateView.as_view(), name="supplier_create"),
    path("suppliers/<int:pk>/", views.SupplierDetailView.as_view(), name="supplier_detail"),
    path("suppliers/<int:pk>/edit/", views.SupplierUpdateView.as_view(), name="supplier_update"),
    path("suppliers/<int:pk>/delete/", views.SupplierDeleteView.as_view(), name="supplier_delete"),
]

urlpatterns += [
    path("receipts/", views.ReceiptListView.as_view(), name="receipt_list"),
    path("receipts/new/", views.ReceiptCreateView.as_view(), name="receipt_create"),
    path("receipts/<int:pk>/", views.ReceiptDetailView.as_view(), name="receipt_detail"),
]

urlpatterns += [
    path("low-stock/", views.LowStockListView.as_view(), name="low_stock"),
    path("expiring/", views.ExpiringReceiptListView.as_view(), name="expiring"),
]
