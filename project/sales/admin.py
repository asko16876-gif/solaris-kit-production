from django.contrib import admin, messages

from .models import (
    Client,
    Order,
    OrderItem,
    OrderReturn,
    OrderReturnItem,
    ReturnNotification,
)
from .services import OrderServiceError, change_order_status


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("packages_reserved",)

    def _is_editable_order(self, request, obj=None) -> bool:
        if obj is None:
            return True
        return obj.status == Order.Status.NEW

    def has_add_permission(self, request, obj=None) -> bool:
        return super().has_add_permission(request, obj) and self._is_editable_order(request, obj)

    def has_change_permission(self, request, obj=None) -> bool:
        return super().has_change_permission(request, obj) and self._is_editable_order(request, obj)

    def has_delete_permission(self, request, obj=None) -> bool:
        return super().has_delete_permission(request, obj) and self._is_editable_order(request, obj)


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "client_type", "city", "phone", "created_at")
    list_filter = ("client_type", "city")
    search_fields = ("name", "city", "contact_person", "phone")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "client", "status", "manager", "created_at")
    list_filter = ("status", "client__client_type")
    search_fields = ("order_number", "client__name", "manager__username")
    readonly_fields = ("order_number", "status", "created_at")
    inlines = [OrderItemInline]
    actions = ["action_confirm", "action_ship", "action_pay", "action_cancel"]

    def _apply_status_action(self, request, queryset, target_status: str) -> None:
        updated = 0
        for order in queryset:
            try:
                change_order_status(order.pk, target_status)
                updated += 1
            except Exception as exc:
                self.message_user(request, f"{order.order_number}: {exc}", level=messages.ERROR)
        if updated:
            self.message_user(request, f"Обновлено заказов: {updated}.", level=messages.SUCCESS)

    @admin.action(description="Подтвердить выбранные заказы")
    def action_confirm(self, request, queryset):
        self._apply_status_action(request, queryset, Order.Status.CONFIRMED)

    @admin.action(description="Отметить выбранные заказы как отгруженные")
    def action_ship(self, request, queryset):
        self._apply_status_action(request, queryset, Order.Status.SHIPPED)

    @admin.action(description="Отметить выбранные заказы как оплаченные")
    def action_pay(self, request, queryset):
        self._apply_status_action(request, queryset, Order.Status.PAID)

    @admin.action(description="Отменить выбранные заказы")
    def action_cancel(self, request, queryset):
        self._apply_status_action(request, queryset, Order.Status.CANCELLED)


class _ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(OrderReturn)
class OrderReturnAdmin(_ReadOnlyAdmin):
    list_display = ("return_number", "order", "registered_by", "created_at")
    list_filter = ("created_at",)
    search_fields = ("return_number", "order__order_number", "order__client__name")


@admin.register(OrderReturnItem)
class OrderReturnItemAdmin(_ReadOnlyAdmin):
    list_display = ("order_return", "order_item", "quantity", "disposition", "reason")
    list_filter = ("disposition", "reason")
    search_fields = ("order_return__return_number", "order_item__batch__batch_number")


@admin.register(ReturnNotification)
class ReturnNotificationAdmin(_ReadOnlyAdmin):
    list_display = ("recipient", "order_return", "subject", "created_at", "read_at")
    list_filter = ("read_at", "created_at")
    search_fields = ("subject", "recipient__username", "order_return__return_number")[cite: 2]