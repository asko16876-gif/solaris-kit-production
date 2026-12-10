from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from .models import Order, OrderItem, OrderReturn, OrderReturnItem, ReturnNotification


class OrderServiceError(Exception):
    pass


class InvalidOrderTransitionError(OrderServiceError):
    pass


def generate_order_number() -> str:
    year = timezone.now().year
    prefix = f"ORD-{year}-"
    last_order = Order.objects.filter(order_number__startswith=prefix).order_by("-order_number").first()
    if not last_order:
        return f"{prefix}0001"
    num = int(last_order.order_number.split("-")[-1]) + 1
    return f"{prefix}{num:04d}"


@transaction.atomic
def confirm_order(order_id: int) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != Order.Status.NEW:
        raise InvalidOrderTransitionError("Подтвердить можно только новый заказ.")

    items = order.items.select_related("batch").all()
    if not items.exists():
        raise OrderServiceError("Нельзя подтвердить пустой заказ.")

    from production.services import reserve_packages
    reservations = [(item.batch_id, item.quantity) for item in items]
    reserve_packages(reservations)

    for item in items:
        item.packages_reserved = item.quantity
        item.save(update_fields=["packages_reserved"])

    order.status = Order.Status.CONFIRMED
    order.save(update_fields=["status"])
    return order


@transaction.atomic
def cancel_order(order_id: int) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status in [Order.Status.SHIPPED, Order.Status.PAID]:
        raise InvalidOrderTransitionError("Нельзя отменить уже отгруженный или оплаченный заказ.")

    if order.status == Order.Status.CONFIRMED:
        from production.services import release_packages
        releases = [(item.batch_id, item.packages_reserved) for item in order.items.all() if item.packages_reserved > 0]
        if releases:
            release_packages(releases)
        order.items.update(packages_reserved=0)

    order.status = Order.Status.CANCELLED
    order.save(update_fields=["status"])
    return order