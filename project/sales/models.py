from django.db import models
from django.conf import settings


class Client(models.Model):
    class ClientType(models.TextChoices):
        RETAIL = "retail", "Розничный"
        WHOLESALE = "wholesale", "Оптовый"

    name = models.CharField(max_length=255, verbose_name="Имя / Название")
    client_type = models.CharField(
        max_length=20, 
        choices=ClientType.choices, 
        default=ClientType.RETAIL, 
        verbose_name="Тип клиента"
    )
    contact_person = models.CharField(max_length=255, blank=True, null=True, verbose_name="Контактное лицо")
    phone = models.CharField(max_length=50, verbose_name="Телефон")
    address = models.TextField(blank=True, null=True, verbose_name="Адрес")
    city = models.CharField(max_length=100, default="Ташкент", verbose_name="Город")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    def str(self):
        return f"{self.name} ({self.get_client_type_display()})"


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Новый"
        CONFIRMED = "confirmed", "Подтвержден"
        PAID = "paid", "Оплачен"
        SHIPPED = "shipped", "Отгружен"
        CANCELLED = "cancelled", "Отменен"

    order_number = models.CharField(max_length=50, unique=True, verbose_name="Номер заказа")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="orders", verbose_name="Клиент")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, verbose_name="Статус")
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        verbose_name="Менеджер"
    )
    comment = models.TextField(blank=True, null=True, verbose_name="Комментарий")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    def str(self):
        return f"Заказ №{self.order_number}"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items", verbose_name="Заказ")
    batch = models.ForeignKey("production.Batch", on_delete=models.PROTECT, verbose_name="Партия продукции")
    quantity = models.PositiveIntegerField(verbose_name="Количество")
    packages_reserved = models.PositiveIntegerField(default=0, verbose_name="Зарезервировано упаковок")


class OrderReturn(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="returns", verbose_name="Заказ")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата возврата")
    reason = models.TextField(verbose_name="Причина возврата")