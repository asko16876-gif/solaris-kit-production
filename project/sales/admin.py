from django.contrib import admin
from .models import Client, Order, OrderItem, OrderReturn


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "client_type", "city", "phone")
    search_fields = ("name", "city")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "client", "status", "created_at", "manager")
    inlines = [OrderItemInline]