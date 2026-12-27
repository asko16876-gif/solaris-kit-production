from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from production.services import release_packages, reserve_packages

from .models import Order, OrderItem, OrderReturn, OrderReturnItem, ReturnNotification


class OrderServiceError(Exception):
    pass


class InvalidOrderTransitionError(OrderServiceError):
    pass


class EmptyOrderError(OrderServiceError):
    pass


class ReturnNotAllowedError(OrderServiceError):
    pass


class InvalidReturnError(OrderServiceError):
    pass


class ReturnQuantityError(OrderServiceError):
    pass


ALLOWED_ORDER_TRANSITIONS = {
    Order.Status.NEW: {Order.Status.CONFIRMED, Order.Status.CANCELLED},
    Order.Status.CONFIRMED: {Order.Status.SHIPPED, Order.Status.CANCELLED},
    Order.Status.SHIPPED: {Order.Status.PAID},
    Order.Status.PAID: set(),
    Order.Status.CANCELLED: set(),
}


def _next_yearly_number(model_cls, field_name: str, prefix_code: str, max_attempts: int = 20) -> str:
    year = timezone.localdate().year
    prefix = f"{prefix_code}-{year}-"
    for _ in range(max_attempts):
        last_obj = (
            model_cls.objects.filter(**{f"{field_name}__startswith": prefix})
            .order_by(f"-{field_name}")
            .values_list(field_name, flat=True)
            .first()
        )
        next_num = 1
        if last_obj:
            try:
                next_num = int(last_obj.split("-")[-1]) + 1
            except (ValueError, IndexError):
                next_num = 1
        candidate = f"{prefix}{next_num:04d}"
        if not model_cls.objects.filter(**{field_name: candidate}).exists():
            return candidate
    raise OrderServiceError(f"Не удалось сгенерировать уникальный номер с префиксом {prefix}.")


def generate_order_number() -> str:
    return _next_yearly_number(Order, "order_number", "ORD")


def generate_return_number() -> str:
    return _next_yearly_number(OrderReturn, "return_number", "RET")


def returnable_quantity(order_item: OrderItem) -> int:
    returned = (
        order_item.return_items.aggregate(total=models.Sum("quantity"))["total"]
        if hasattr(order_item, "return_items")
        else None
    )
    if returned is None:
        returned = OrderReturnItem.objects.filter(order_item=order_item).aggregate(
            total=models.Sum("quantity")
        )["total"] or 0
    return max(0, int(order_item.quantity) - int(returned))


@transaction.atomic
def confirm_order(order_id: int) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != Order.Status.NEW:
        raise InvalidOrderTransitionError("Подтвердить можно только заказ в статусе «новый».")

    items = list(order.items.select_for_update().select_related("batch").order_by("pk"))
    if not items:
        raise EmptyOrderError("Нельзя подтвердить пустой заказ.")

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
    if order.status not in (Order.Status.NEW, Order.Status.CONFIRMED):
        raise InvalidOrderTransitionError(
            f"Нельзя отменить заказ в статусе «{order.get_status_display()}»."
        )

    items = list(order.items.select_for_update().order_by("pk"))
    if order.status == Order.Status.CONFIRMED:
        releases = [
            (item.batch_id, item.packages_reserved)
            for item in items
            if item.packages_reserved > 0
        ]
        if releases:
            release_packages(releases)
        for item in items:
            if item.packages_reserved != 0:
                item.packages_reserved = 0
                item.save(update_fields=["packages_reserved"])

    order.status = Order.Status.CANCELLED
    order.save(update_fields=["status"])
    return order


@transaction.atomic
def change_order_status(order_id: int, new_status: str) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise InvalidOrderTransitionError(
            f"Переход из статуса «{order.get_status_display()}» в «{dict(Order.Status.choices).get(new_status, new_status)}» запрещён."
        )
    if new_status == Order.Status.CONFIRMED:
        return confirm_order(order.pk)
    if new_status == Order.Status.CANCELLED:
        return cancel_order(order.pk)

    order.status = new_status
    order.save(update_fields=["status"])
    return order


def _build_return_notification_text(order_return: OrderReturn, items_data: list[dict]) -> tuple[str, str]:
    order = order_return.order
    client = order.client
    actor = order_return.registered_by.get_full_name() or order_return.registered_by.get_username()
    subject = f"Оформлен возврат {order_return.return_number} по заказу {order.order_number}"

    lines = [
        f"Номер возврата: {order_return.return_number}",
        f"Дата оформления: {timezone.localtime(order_return.created_at).strftime('%d.%m.%Y %H:%M')}",
        f"Заказ: {order.order_number} (статус: {order.get_status_display()})",
        f"Клиент: {client.name} ({client.get_client_type_display()}), г. {client.city}, тел.: {client.phone or '—'}",
        f"Оформил: {actor}",
        "",
        "Позиции возврата:",
    ]

    total_qty = 0
    total_amount = Decimal("0.00")
    restock_qty = 0
    write_off_qty = 0

    for entry in items_data:
        item: OrderItem = entry["order_item"]
        qty: int = entry["quantity"]
        disposition: str = entry["disposition"]
        reason: str = entry["reason"]
        reason_comment: str = entry["reason_comment"]
        line_sum = Decimal(qty) * item.price

        total_qty += qty
        total_amount += line_sum
        if disposition == OrderReturnItem.Disposition.RESTOCK:
            restock_qty += qty
        else:
            write_off_qty += qty

        reason_label = dict(OrderReturnItem.Reason.choices).get(reason, reason)
        disp_label = dict(OrderReturnItem.Disposition.choices).get(disposition, disposition)
        reason_part = f"{reason_label}" + (f" ({reason_comment})" if reason_comment else "")
        lines.append(
            f"- {item.batch.product.name} | партия {item.batch.batch_number} | "
            f"{qty} уп. × {item.price} сум = {line_sum} сум | {disp_label} | причина: {reason_part}"
        )

    lines.extend([
        "",
        f"Итого упаковок: {total_qty}",
        f"Итого сумма возврата: {total_amount} сум",
        f"Возвращено в продажу: {restock_qty} уп.",
        f"Списано: {write_off_qty} уп.",
        f"Общий комментарий: {order_return.comment or '—'}",
    ])
    return subject, "\n".join(lines)


@transaction.atomic
def register_return(
    *,
    order_id: int,
    lines: list,
    registered_by,
    comment: str = "",
) -> OrderReturn:
    order = Order.objects.select_for_update().select_related("client").get(pk=order_id)
    if order.status not in (Order.Status.SHIPPED, Order.Status.PAID):
        raise ReturnNotAllowedError(
            f"Возврат возможен только для отгруженного или оплаченного заказа (сейчас: «{order.get_status_display()}»)."
        )

    if not lines:
        raise InvalidReturnError("Нельзя оформить пустой возврат.")

    order_items_map = {
        oi.pk: oi
        for oi in order.items.select_for_update()
        .select_related("batch", "batch__product")
        .order_by("pk")
    }

    seen_item_ids = set()
    normalized_lines = []
    restock_by_batch = defaultdict(int)

    valid_dispositions = set(OrderReturnItem.Disposition.values)
    valid_reasons = set(OrderReturnItem.Reason.values)

    for raw_line in lines:
        if len(raw_line) == 5:
            order_item_id, qty, disposition, reason, reason_comment = raw_line
        elif len(raw_line) == 4:
            order_item_id, qty, disposition, reason = raw_line
            reason_comment = ""
        else:
            raise InvalidReturnError("Некорректный формат строки возврата.")

        if order_item_id not in order_items_map:
            raise InvalidReturnError(f"Позиция заказа №{order_item_id} не относится к заказу {order.order_number}.")
        if order_item_id in seen_item_ids:
            raise InvalidReturnError(f"Позиция заказа №{order_item_id} повторяется в возврате.")
        seen_item_ids.add(order_item_id)

        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise InvalidReturnError("Количество возврата должно быть положительным целым числом.")

        if disposition not in valid_dispositions:
            raise InvalidReturnError(f"Недопустимое решение по возврату: {disposition}.")
        if reason not in valid_reasons:
            raise InvalidReturnError(f"Недопустимая причина возврата: {reason}.")

        clean_reason_comment = (reason_comment or "").strip()
        if reason == OrderReturnItem.Reason.OTHER and not clean_reason_comment:
            raise InvalidReturnError("Для причины «Другое» необходимо указать комментарий.")

        oi = order_items_map[order_item_id]
        already_returned = (
            OrderReturnItem.objects.filter(order_item=oi)
            .aggregate(total=models.Sum("quantity"))["total"]
            or 0
        )
        available_to_return = oi.quantity - int(already_returned)
        if qty > available_to_return:
            raise ReturnQuantityError(
                f"Нельзя вернуть {qty} уп.: по позиции осталось вернуть {available_to_return}."
            )

        if disposition == OrderReturnItem.Disposition.RESTOCK:
            restock_by_batch[oi.batch_id] += qty

        normalized_lines.append({
            "order_item": oi,
            "quantity": qty,
            "disposition": disposition,
            "reason": reason,
            "reason_comment": clean_reason_comment,
        })

    if restock_by_batch:
        release_packages(list(restock_by_batch.items()))

    order_return = OrderReturn.objects.create(
        return_number=generate_return_number(),
        order=order,
        registered_by=registered_by,
        comment=(comment or "").strip(),
    )

    for entry in normalized_lines:
        OrderReturnItem.objects.create(
            order_return=order_return,
            order_item=entry["order_item"],
            quantity=entry["quantity"],
            disposition=entry["disposition"],
            reason=entry["reason"],
            reason_comment=entry["reason_comment"],
        )

    subject, body = _build_return_notification_text(order_return, normalized_lines)
    UserModel = get_user_model()
    superusers = list(UserModel.objects.filter(is_active=True, is_superuser=True))

    for su in superusers:
        try:
            ReturnNotification.objects.create(
                recipient=su,
                order_return=order_return,
                subject=subject,
                message=body,
            )
        except IntegrityError as exc:
            raise OrderServiceError("Уведомление по этому возврату уже существует.") from exc

    recipient_emails = [su.email.strip() for su in superusers if su.email and su.email.strip()]
    if recipient_emails:
        from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None) or "noreply@solaris.local"
        transaction.on_commit(
            lambda subj=subject, msg=body, sender=from_email, emails=recipient_emails: send_mail(
                subj,
                msg,
                sender,
                emails,
                fail_silently=True,
            )
        )

    order_return.notified_count = len(superusers)
    return order_return[cite: 2]