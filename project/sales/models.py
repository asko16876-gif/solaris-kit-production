from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q, Sum


class Client(models.Model):
    class Type(models.TextChoices):
        PHARMACY = "pharmacy", "Аптека"
        SHOP = "shop", "Магазин"
        DISTRIBUTOR = "distributor", "Дистрибьютор"

    name = models.CharField(max_length=200, verbose_name="Название")
    client_type = models.CharField(
        max_length=20,
        choices=Type.choices,
        verbose_name="Тип клиента",
    )
    contact_person = models.CharField(max_length=150, blank=True, verbose_name="Контактное лицо")
    phone = models.CharField(max_length=50, blank=True, verbose_name="Телефон")
    address = models.CharField(max_length=255, blank=True, verbose_name="Адрес")
    city = models.CharField(max_length=100, verbose_name="Город")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        ordering = ["name"]
        verbose_name = "Клиент"
        verbose_name_plural = "Клиенты"
        indexes = [
            models.Index(fields=["name"], name="sales_client_name_idx"),
            models.Index(fields=["city"], name="sales_client_city_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_client_type_display()})"


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "новый"
        CONFIRMED = "confirmed", "подтверждён"
        SHIPPED = "shipped", "отгружен"
        PAID = "paid", "оплачен"
        CANCELLED = "cancelled", "отменён"

    STATUS_BADGE_MAP = {
        Status.NEW: "secondary",
        Status.CONFIRMED: "primary",
        Status.SHIPPED: "info",
        Status.PAID: "success",
        Status.CANCELLED: "danger",
    }

    order_number = models.CharField(
        max_length=20,
        unique=True,
        editable=False,
        verbose_name="Номер заказа",
    )
    client = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Клиент",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        verbose_name="Статус",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Менеджер",
    )
    comment = models.TextField(blank=True, verbose_name="Комментарий")

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Заказ"
        verbose_name_plural = "Заказы"

    def __str__(self) -> str:
        return self.order_number

    @property
    def status_badge_class(self) -> str:
        color = self.STATUS_BADGE_MAP.get(self.status, "secondary")
        return f"text-bg-{color}"

    def get_total(self) -> Decimal:
        result = self.items.aggregate(
            total=Sum(
                F("quantity") * F("price"),
                output_field=models.DecimalField(max_digits=12, decimal_places=2),
            )
        )["total"]
        return result if result is not None else Decimal("0.00")

    @property
    def return_state(self) -> str:
        totals = self.items.aggregate(
            sold=Sum("quantity"),
            returned=Sum("return_items__quantity"),
        )
        sold = totals["sold"] or 0
        returned = totals["returned"] or 0
        if sold <= 0 or returned <= 0:
            return "none"
        if returned >= sold:
            return "full"
        return "partial"


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Заказ",
    )
    batch = models.ForeignKey(
        "production.ProductionBatch",
        on_delete=models.PROTECT,
        related_name="order_items",
        verbose_name="Партия",
    )
    quantity = models.PositiveIntegerField(verbose_name="Количество упаковок")
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name="Цена за упаковку",
    )
    packages_reserved = models.PositiveIntegerField(
        default=0,
        verbose_name="Зарезервировано упаковок",
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Позиция заказа"
        verbose_name_plural = "Позиции заказа"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="sales_orderitem_quantity_gt_zero",
            ),
            models.CheckConstraint(
                condition=Q(packages_reserved__lte=F("quantity")),
                name="sales_orderitem_reserved_lte_quantity",
            ),
            models.UniqueConstraint(
                fields=["order", "batch"],
                name="sales_orderitem_unique_order_batch",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order.order_number} — {self.batch} ({self.quantity} уп.)"

    @property
    def line_total(self) -> Decimal:
        return Decimal(self.quantity) * self.price


class OrderReturn(models.Model):
    return_number = models.CharField(
        max_length=20,
        unique=True,
        editable=False,
        verbose_name="Номер возврата",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="returns",
        verbose_name="Заказ",
    )
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="registered_returns",
        verbose_name="Оформил",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата возврата")
    comment = models.TextField(blank=True, verbose_name="Комментарий")

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Возврат"
        verbose_name_plural = "Возвраты"

    def __str__(self) -> str:
        return self.return_number

    def get_packages(self) -> int:
        total = self.items.aggregate(total=Sum("quantity"))["total"]
        return int(total or 0)

    def get_total(self) -> Decimal:
        total = self.items.aggregate(
            amount=Sum(
                F("quantity") * F("order_item__price"),
                output_field=models.DecimalField(max_digits=12, decimal_places=2),
            )
        )["amount"]
        return total if total is not None else Decimal("0.00")


class OrderReturnItem(models.Model):
    class Disposition(models.TextChoices):
        RESTOCK = "restock", "Вернуть в продажу"
        WRITE_OFF = "write_off", "Списать"

    class Reason(models.TextChoices):
        DEFECT = "defect", "Брак или повреждение"
        EXPIRED = "expired", "Истёк срок годности"
        WRONG_ITEM = "wrong_item", "Ошибочная отгрузка"
        CUSTOMER_REFUSAL = "customer_refusal", "Отказ клиента"
        OTHER = "other", "Другое"

    order_return = models.ForeignKey(
        OrderReturn,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Возврат",
    )
    order_item = models.ForeignKey(
        OrderItem,
        on_delete=models.PROTECT,
        related_name="return_items",
        verbose_name="Позиция заказа",
    )
    quantity = models.PositiveIntegerField(verbose_name="Количество упаковок")
    disposition = models.CharField(
        max_length=20,
        choices=Disposition.choices,
        default=Disposition.RESTOCK,
        verbose_name="Решение",
    )
    reason = models.CharField(
        max_length=20,
        choices=Reason.choices,
        verbose_name="Причина",
    )
    reason_comment = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Комментарий к причине",
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Позиция возврата"
        verbose_name_plural = "Позиции возврата"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="sales_orderreturnitem_quantity_gt_zero",
            ),
            models.UniqueConstraint(
                fields=["order_return", "order_item"],
                name="sales_orderreturnitem_unique_return_item",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order_return.return_number} — {self.order_item.batch} ({self.quantity} уп.)"

    @property
    def line_total(self) -> Decimal:
        return Decimal(self.quantity) * self.order_item.price


class ReturnNotification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="return_notifications",
        verbose_name="Получатель",
    )
    order_return = models.ForeignKey(
        OrderReturn,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="Возврат",
    )
    subject = models.CharField(max_length=200, verbose_name="Тема")
    message = models.TextField(verbose_name="Текст уведомления")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    read_at = models.DateTimeField(null=True, blank=True, verbose_name="Прочитано")

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Уведомление о возврате"
        verbose_name_plural = "Уведомления о возвратах"
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "order_return"],
                name="sales_returnnotification_unique_recipient_return",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.subject} -> {self.recipient}"

    @property
    def is_read(self) -> bool:
        return self.read_at is not None[cite: 2]