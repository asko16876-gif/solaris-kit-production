# Интеграционные контракты Solaris

> **Статус: ОБЯЗАТЕЛЕН для всех трёх разработчиков.** Владелец документа — Архитектор.
> Менять названия моделей, полей, сервисов и URL из этого файла нельзя. Если контракт мешает
> работе — разработчик пишет запрос архитектору (шаблон в `docs/FILE_OWNERSHIP.md`, раздел 5).
> Спорные места и принятые допущения — в `docs/ARCHITECTURAL_DECISIONS.md` (ссылки вида **AD-xx**).

Условные обозначения: «ГОТОВО» — уже есть в репозиторийной основе и проверено тестами;
«ПО КОНТРАКТУ» — ещё не написано, будет сделано владельцем приложения строго по этому описанию.

---

## 1. Приложения, владельцы и направление зависимостей

| Приложение | Владелец | Зависит от |
|---|---|---|
| `config` (общее: настройки, роли, шаблоны) | Архитектор | — |
| `warehouse` | Архитектор | `config` |
| `production` | Production Developer | `config`, `warehouse` |
| `sales` | Sales Developer | `config`, `production`, `warehouse` (только `selectors`) |

**Правило зависимостей:** импорт разрешён только «вниз по таблице». `warehouse` НЕ импортирует `production` и `sales`;
`production` НЕ импортирует `sales`. Циклические импорты запрещены.

**Что именно можно импортировать из чужого приложения:**

| Откуда | Что разрешено |
|---|---|
| `warehouse` | `warehouse.models`, `warehouse.services`, `warehouse.selectors`, `warehouse.seed_data` (только в seed-командах) |
| `production` | `production.models`, `production.services`, `production.selectors` |
| `config` | `config.roles`, `config.forms`, `config.seed_utils`, `config.views` (только заготовки), шаблонные теги `solaris_tags` |

Внешние ключи на модели другого приложения указываются **строкой** (`"warehouse.RawMaterial"`), а не импортом класса.
Пользователь — всегда `settings.AUTH_USER_MODEL`.

---

## 2. Владение моделями

| Модель | Приложение | Примечание |
|---|---|---|
| Supplier, RawMaterial, MaterialReceipt | warehouse | из ТЗ |
| MaterialConsumption, MaterialConsumptionLine | warehouse | **добавлено** (журнал списаний, AD-06) |
| Category, Product, RecipeItem, ProductionBatch | production | из ТЗ |
| Client, Order, OrderItem | sales | из ТЗ |
| OrderReturn, OrderReturnItem, ReturnNotification | sales | **добавлено** (возвраты продукции и уведомления администратору, AD-28) |

Связи между приложениями (все `on_delete=PROTECT`, кроме указанных):

```
production.RecipeItem.raw_material      -> warehouse.RawMaterial
production.RecipeItem.product           -> production.Product        (CASCADE)
production.ProductionBatch.product      -> production.Product
sales.OrderItem.batch                   -> production.ProductionBatch
sales.OrderItem.order                   -> sales.Order               (CASCADE)
sales.Order.client                      -> sales.Client
sales.OrderReturn.order                 -> sales.Order
sales.OrderReturn.registered_by         -> AUTH_USER_MODEL
sales.OrderReturnItem.order_return      -> sales.OrderReturn        (CASCADE)
sales.OrderReturnItem.order_item        -> sales.OrderItem
sales.ReturnNotification.order_return   -> sales.OrderReturn        (CASCADE)
sales.ReturnNotification.recipient      -> AUTH_USER_MODEL          (CASCADE)
```

Дублировать модели в другом приложении запрещено.

---

## 3. Точная спецификация моделей

Общие правила: деньги и количества сырья — только `DecimalField`/`Decimal`, **никогда `float`**;
количества упаковок — целые (`PositiveIntegerField`). Все значения `choices` хранятся латинскими кодами,
в интерфейсе показываются русские подписи. Все `verbose_name` — на русском. `__str__` возвращает понятное название.

Точность: количества сырья `max_digits=12, decimal_places=3`; цены и суммы `max_digits=12, decimal_places=2`.

### 3.1. warehouse (РЕАЛИЗОВАНО — Архитектор, проверено тестами)

**Supplier** — `ordering = ["name"]`

| Поле | Тип | Параметры |
|---|---|---|
| name | CharField(200) | unique |
| country | CharField(100) | blank=True |
| phone | CharField(50) | blank=True |
| email | EmailField | blank=True |
| is_active | BooleanField | default=True |

**RawMaterial** — `ordering = ["name"]`

| Поле | Тип | Параметры |
|---|---|---|
| name | CharField(200) | unique |
| unit | CharField(10) | choices: `kg`=«кг», `g`=«г», `l`=«л», `pcs`=«шт» (класс `RawMaterial.Unit`) |
| quantity_in_stock | DecimalField(12,3) | default=0; CheckConstraint `>= 0` |
| min_quantity | DecimalField(12,3) | default=0; CheckConstraint `>= 0` |
| supplier | ForeignKey(Supplier) | PROTECT, related_name=`raw_materials` |

Свойство `is_low_stock` = `quantity_in_stock < min_quantity` (строго «меньше», как в ТЗ).
Остаток `quantity_in_stock` меняется **только** через `warehouse.services` (AD-13).

**MaterialReceipt** — `ordering = ["-received_at", "-id"]`

| Поле | Тип | Параметры |
|---|---|---|
| material | ForeignKey(RawMaterial) | PROTECT, related_name=`receipts` |
| supplier | ForeignKey(Supplier) | PROTECT, related_name=`receipts` |
| quantity | DecimalField(12,3) | CheckConstraint `> 0` |
| price_per_unit | DecimalField(14,4) | **в долларах США (USD) за единицу сырья**; CheckConstraint `>= 0` (AD-12) |
| exchange_rate | DecimalField(12,2) | **курс: сумов за 1 USD на день поступления**; вводится вручную при каждом поступлении; CheckConstraint `> 0` (AD-12) |
| received_at | DateField | default=сегодня (`timezone.localdate`) |
| expiry_date | DateField | null=True, blank=True; валидация: не раньше `received_at`; индекс |
| received_by | ForeignKey(AUTH_USER_MODEL) | PROTECT, related_name=`material_receipts` |

Свойства (не поля): `total_usd` = `quantity × price_per_unit`; `price_per_unit_uzs` = `price_per_unit × exchange_rate`;
`total_uzs` = `total_usd × exchange_rate` (округление до сума по правилу ROUND_HALF_UP).
Поступление после создания не редактируется и не удаляется (AD-13).

**MaterialConsumption** (журнал операций списания)

| Поле | Тип | Параметры |
|---|---|---|
| reference | CharField(100) | **unique** — идентификатор операции, защита от повторного списания |
| created_at | DateTimeField | auto_now_add |

**MaterialConsumptionLine**

| Поле | Тип | Параметры |
|---|---|---|
| consumption | ForeignKey(MaterialConsumption) | CASCADE, related_name=`lines` |
| material | ForeignKey(RawMaterial) | PROTECT, related_name=`consumption_lines` |
| quantity | DecimalField(12,3) | CheckConstraint `> 0` |

### 3.2. production (ПО КОНТРАКТУ — реализует Production Developer)

**Category** — `ordering = ["name"]`

| Поле | Тип | Параметры |
|---|---|---|
| name | CharField(100) | unique |
| slug | SlugField(100, allow_unicode=True) | unique; если пусто — заполняется из `name` автоматически |

**Product** — `ordering = ["name"]`

| Поле | Тип | Параметры |
|---|---|---|
| name | CharField(200) | unique |
| category | ForeignKey(Category) | PROTECT, related_name=`products` |
| form | CharField(20) | choices (`Product.Form`): `tablets`=«Таблетки», `capsules`=«Капсулы», `syrup`=«Сироп», `powder`=«Порошок» |
| units_per_package | PositiveIntegerField | CheckConstraint `> 0` (справочное: «60 таблеток в упаковке», в расчётах не участвует, AD-22) |
| price | DecimalField(12,2) | CheckConstraint `>= 0` |
| description | TextField | blank=True |
| image | ImageField(upload_to="products/") | blank=True, null=True |
| is_active | BooleanField | default=True |

**RecipeItem**

| Поле | Тип | Параметры |
|---|---|---|
| product | ForeignKey(Product) | CASCADE, related_name=`recipe_items` |
| raw_material | ForeignKey("warehouse.RawMaterial") | PROTECT, related_name=`recipe_items` |
| quantity_per_package | DecimalField(12,3) | CheckConstraint `> 0`; выражено в единице `raw_material.unit` (AD-15) |

`UniqueConstraint(product, raw_material)` — одно сырьё в рецептуре продукта не более одного раза.

**ProductionBatch** — `ordering = ["-produced_at", "-id"]`

| Поле | Тип | Параметры |
|---|---|---|
| batch_number | CharField(20) | unique, `editable=False`, формат `SOL-YYYY-NNNN` (AD-11) |
| product | ForeignKey(Product) | PROTECT, related_name=`batches` |
| packages_count | PositiveIntegerField | CheckConstraint `> 0` |
| produced_at | DateField | default=сегодня |
| expiry_date | DateField | обязательное; валидация: позже `produced_at` |
| status | CharField(20) | choices (`ProductionBatch.Status`), default=`planned` |
| packages_available | PositiveIntegerField | default=0; CheckConstraint `packages_available <= packages_count` |
| materials_consumed_at | DateTimeField | null=True, `editable=False` — отметка «сырьё списано» (AD-07) |
| created_by | ForeignKey(AUTH_USER_MODEL) | PROTECT, related_name=`production_batches` |
| created_at | DateTimeField | auto_now_add |

Статусы (`ProductionBatch.Status`):

| Код | Подпись | Цвет бейджа (Bootstrap) |
|---|---|---|
| `planned` | запланирована | secondary |
| `in_production` | в производстве | primary |
| `quality_control` | на контроле качества | warning |
| `ready` | готова | success |
| `defective` | брак | danger |

### 3.3. sales (ПО КОНТРАКТУ — реализует Sales Developer)

**Client** — `ordering = ["name"]`; индексы по `name`, `city`

| Поле | Тип | Параметры |
|---|---|---|
| name | CharField(200) | |
| client_type | CharField(20) | choices (`Client.Type`): `pharmacy`=«Аптека», `shop`=«Магазин», `distributor`=«Дистрибьютор» |
| contact_person | CharField(150) | blank=True |
| phone | CharField(50) | blank=True |
| address | CharField(255) | blank=True |
| city | CharField(100) | |
| created_at | DateTimeField | auto_now_add |

**Order** — `ordering = ["-created_at", "-id"]`

| Поле | Тип | Параметры |
|---|---|---|
| order_number | CharField(20) | unique, `editable=False`, формат `ORD-YYYY-NNNN` (AD-11) |
| client | ForeignKey(Client) | PROTECT, related_name=`orders` |
| status | CharField(20) | choices (`Order.Status`), default=`new` |
| created_at | DateTimeField | auto_now_add |
| manager | ForeignKey(AUTH_USER_MODEL) | PROTECT, related_name=`orders` |
| comment | TextField | blank=True |

Метод `get_total()` → `Decimal` — сумма `quantity × price` по позициям (при пустом заказе `Decimal("0.00")`).

| Код | Подпись | Цвет бейджа |
|---|---|---|
| `new` | новый | secondary |
| `confirmed` | подтверждён | primary |
| `shipped` | отгружен | info |
| `paid` | оплачен | success |
| `cancelled` | отменён | danger |

**OrderItem**

| Поле | Тип | Параметры |
|---|---|---|
| order | ForeignKey(Order) | CASCADE, related_name=`items` |
| batch | ForeignKey("production.ProductionBatch") | PROTECT, related_name=`order_items` |
| quantity | PositiveIntegerField | CheckConstraint `> 0` |
| price | DecimalField(12,2) | копия `batch.product.price` в момент **создания** позиции; потом не меняется; в форме только для чтения |
| packages_reserved | PositiveIntegerField | default=0; CheckConstraint `<= quantity` — сколько упаковок реально списано с партии при подтверждении (AD-07) |

`UniqueConstraint(order, batch)` — одна партия в заказе не более одного раза.

**OrderReturn** — возврат продукции по заказу (AD-28); `ordering = ["-created_at", "-id"]`. Создаётся **только** сервисом `register_return`.

| Поле | Тип | Параметры |
|---|---|---|
| return_number | CharField(20) | unique, `editable=False`, формат `RET-YYYY-NNNN` |
| order | ForeignKey(Order) | PROTECT, related_name=`returns` |
| registered_by | ForeignKey(AUTH_USER_MODEL) | PROTECT, related_name=`registered_returns` |
| created_at | DateTimeField | auto_now_add |
| comment | TextField | blank=True |

Метод `get_total()` → `Decimal`: сумма `quantity × order_item.price` по строкам возврата (цена — та, по которой товар продан); `get_packages()` → `int`.

**OrderReturnItem**

| Поле | Тип | Параметры |
|---|---|---|
| order_return | ForeignKey(OrderReturn) | CASCADE, related_name=`items` |
| order_item | ForeignKey(OrderItem) | PROTECT, related_name=`return_items` |
| quantity | PositiveIntegerField | CheckConstraint `> 0` |
| disposition | CharField(20) | choices (`OrderReturnItem.Disposition`): `restock`=«Вернуть в продажу» (по умолчанию), `write_off`=«Списать» |
| reason | CharField(20) | choices (`OrderReturnItem.Reason`): `defect`=«Брак или повреждение», `expired`=«Истёк срок годности», `wrong_item`=«Ошибочная отгрузка», `customer_refusal`=«Отказ клиента», `other`=«Другое» |
| reason_comment | CharField(255) | blank=True; для причины `other` обязателен (проверяется сервисом и формой) |

`UniqueConstraint(order_return, order_item)` — в одном возврате позиция заказа встречается не более одного раза.

**ReturnNotification** — уведомление администратору о возврате (AD-28); `ordering = ["-created_at", "-id"]`.

| Поле | Тип | Параметры |
|---|---|---|
| recipient | ForeignKey(AUTH_USER_MODEL) | CASCADE, related_name=`return_notifications` |
| order_return | ForeignKey(OrderReturn) | CASCADE, related_name=`notifications` |
| subject | CharField(200) | тема («Оформлен возврат RET-2026-0003 по заказу ORD-2026-0007») |
| message | TextField | полный текст со всеми данными возврата, **снимок на момент оформления** (6.6) |
| created_at | DateTimeField | auto_now_add |
| read_at | DateTimeField | null=True, blank=True; `None` = не прочитано |

`UniqueConstraint(recipient, order_return)`.

Производное свойство заказа (не поле): `Order.return_state` → `"none"` / `"partial"` / `"full"` (по сумме `OrderReturnItem.quantity` против `OrderItem.quantity`); статус заказа при возврате **не меняется** (остаётся «отгружен»/«оплачен»).

---

## 4. Контракт складского сервиса — `warehouse/services.py` (РЕАЛИЗОВАНО, проверено тестами)

**Единственное место**, где изменяется `RawMaterial.quantity_in_stock`. Production и Sales
не пишут в это поле напрямую (ни через `save()`, ни через `update()`, ни через админку своих форм).

### 4.1. Типы

```python
from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class Shortage:
    material_id: int
    material_name: str      # «Аскорбиновая кислота»
    unit: str               # подпись единицы: «кг», «г», «л», «шт»
    required: Decimal       # сколько нужно (суммарно по операции)
    available: Decimal      # сколько есть на складе на момент проверки

class WarehouseServiceError(Exception): ...        # базовый класс; str(exc) — готовый русский текст для пользователя
class InvalidRequirementError(WarehouseServiceError): ...   # пустой список, не Decimal, <= 0, >3 знаков, неизвестное сырьё, пустой reference
class InvalidReceiptError(WarehouseServiceError): ...       # неверные данные поступления (receive_material): количество, цена, курс, срок годности
class InsufficientStockError(WarehouseServiceError):         # атрибут .shortages: list[Shortage]
class DuplicateConsumptionError(WarehouseServiceError): ...  # такой reference уже проводился
```

### 4.2. Формат `requirements`

Список пар `(raw_material_id: int, quantity: Decimal)`:

```python
requirements = [
    (12, Decimal("1.500")),
    (7,  Decimal("0.250")),
]
```

Правила: `quantity` — `Decimal` (не `float`, не `str`), строго `> 0`, не более 3 знаков после запятой;
повторы одного `raw_material_id` суммируются; пустой список — `InvalidRequirementError`.
Количество уже выражено в единице самого сырья (`RawMaterial.unit`), пересчёта единиц нет (AD-15).

Отвергаются (`InvalidRequirementError`): `float`, `str`, `int` вместо `Decimal`, `bool`, `NaN`, бесконечность, ноль, отрицательные
числа, больше 3 знаков после запятой, `raw_material_id` не типа `int` (в том числе `bool` и `float`), несуществующее сырьё
(сообщение называет номера: «Сырьё не найдено: №123, №456.»). Ничего из этого не меняет остатки.

### 4.3. Функции

```python
def check_materials_available(requirements) -> list[Shortage]:
    """Только проверка, без блокировок и записи. Для ранних подсказок в формах. Пустой список = хватает."""

def consume_materials(requirements, reference: str) -> MaterialConsumption:
    """
    Атомарное списание нескольких материалов за ОДНУ операцию.
    - внутри transaction.atomic();
    - строки RawMaterial блокируются select_for_update(), порядок блокировки: по pk (против взаимных блокировок);
    - при нехватке ХОТЬ ОДНОГО материала поднимает InsufficientStockError, остатки не меняются вообще;
    - reference обязателен (непустая строка), повторный вызов с тем же reference ->
      DuplicateConsumptionError, остатки не меняются;
    - при успехе создаёт MaterialConsumption + MaterialConsumptionLine и уменьшает остатки;
    - возвращает созданный MaterialConsumption.
    """

def receive_material(*, material, supplier, quantity: Decimal, price_per_unit: Decimal,
                     exchange_rate: Decimal, received_by, received_at=None, expiry_date=None) -> MaterialReceipt:
    """Атомарно создаёт MaterialReceipt и увеличивает остаток (блокировка строки сырья).
    price_per_unit — в USD; exchange_rate — сумов за 1 USD (оба > 0 / >= 0 как в модели)."""
```

Формат `reference` для производства: `f"production_batch:{batch.pk}"`. Пробелы по краям `reference` обрезаются.

Особенности реализации (проверены тестами, на них можно полагаться):

* `consume_materials` вызывается **внутри** `transaction.atomic()` вызывающего кода: если после списания что-то упало и
  транзакция откатилась, списание откатывается вместе с ней (остатки и запись журнала). Поэтому смена статуса партии и списание
  сырья делаются в одной транзакции.
* Неудачная операция (`InsufficientStockError`) **не «сжигает»** `reference`: после пополнения склада ту же операцию можно повторить.
* Если одновременно (из двух потоков) запускается одна и та же операция, ровно одна успеет, вторая получит `DuplicateConsumptionError`.
* Если `reference` уже проведён, сначала сообщается `DuplicateConsumptionError`, даже когда остатка уже не хватает.
* `receive_material` проверяет данные сам и поднимает `InvalidReceiptError`: количество `> 0` и не более 3 знаков, цена `>= 0` и не более
  4 знаков, курс `> 0` и не более 2 знаков, срок годности не раньше даты поступления. Дата поступления по умолчанию — сегодня.

### 4.4. Формат ошибки

`str(InsufficientStockError)` — готовая русская строка, показывается пользователю как есть:

```
Недостаточно сырья: «Аскорбиновая кислота» — нужно 12,5 кг, на складе 10 кг; «Желатин (капсулы)» — нужно 3 кг, на складе 0 кг
```

Числа без лишних нулей, десятичный разделитель — запятая. Представление вызывающего кода:
`messages.error(request, str(exc))`.

### 4.5. Что ещё есть в `warehouse/selectors.py` (только чтение)

```python
def low_stock_materials() -> QuerySet[RawMaterial]      # quantity_in_stock < min_quantity (F-выражение)
def low_stock_count() -> int
def expiring_receipts(days: int = settings.EXPIRY_WARNING_DAYS, today=None) -> QuerySet[MaterialReceipt]
    # today <= expiry_date <= today + days
```

Dashboard (Sales) берёт «число видов сырья ниже минимума» **только** из `low_stock_count()`.

Граничные случаи (тесты): остаток **равный** минимуму — не «ниже минимума»; сырьё с минимумом 0 никогда не считается низким;
в `expiring_receipts` попадают поступления со сроком от сегодня до `today + days` **включительно**, не попадают «вчера»,
«+31 день» и записи без срока; результат отсортирован по `expiry_date`.

---

## 5. Контракт готовой продукции — `production/` (ПО КОНТРАКТУ)

### 5.1. Переходы статусов партии

```
planned ──► in_production ──► quality_control ──► ready
                 │                   │
                 └──────► defective ◄┘
```

Любой другой переход запрещён (`InvalidTransitionError`). `ready` и `defective` — конечные статусы (AD-08).
Статус партии меняется **только** функцией `change_batch_status` — ни Sales, ни админка, ни view не пишут в `status` напрямую.

### 5.2. `production/services.py`

```python
class ProductionServiceError(Exception): ...     # str(exc) — русский текст для пользователя
class InvalidTransitionError(ProductionServiceError): ...
class EmptyRecipeError(ProductionServiceError): ...      # у продукта нет рецептуры — запускать нельзя
class RecipeLockedError(ProductionServiceError): ...     # рецептуру менять нельзя
class BatchNotAvailableError(ProductionServiceError):    # атрибут .shortages: list[BatchShortage]
class PackageReleaseError(ProductionServiceError): ...   # попытка вернуть больше, чем списано / произведено

@dataclass(frozen=True)
class BatchShortage:
    batch_id: int
    batch_number: str
    product_name: str
    requested: int
    available: int
    status: str            # код статуса партии

def generate_batch_number() -> str
    # «SOL-2026-0001»: год текущей даты + сквозной номер внутри года, без дублей при одновременных запросах

def change_batch_status(batch_id: int, new_status: str) -> ProductionBatch:
    """
    transaction.atomic() + select_for_update() на партию. Проверяет переход по схеме 5.1.
    planned -> in_production:
        * у продукта должна быть рецептура (иначе EmptyRecipeError);
        * requirements = [(item.raw_material_id, item.quantity_per_package * batch.packages_count) ...];
        * warehouse.services.consume_materials(requirements, reference=f"production_batch:{batch.pk}");
        * materials_consumed_at = now;  при InsufficientStockError статус и остатки НЕ меняются;
        * повторный вызов невозможен: из in_production в in_production переход запрещён.
    quality_control -> ready:  packages_available = packages_count.
    in_production|quality_control -> defective:  packages_available = 0; сырьё на склад НЕ возвращается (AD-18).
    """

def reserve_packages(reservations) -> None
def release_packages(releases) -> None
```

### 5.3. Интерфейс для Sales: `reserve_packages` / `release_packages`

Это **единственный** способ изменить `ProductionBatch.packages_available`. Sales сам это поле не меняет.

```python
reserve_packages([(batch_id, packages), ...])   # уменьшить доступное количество
release_packages([(batch_id, packages), ...])   # вернуть
```

`reserve_packages` (внутри `transaction.atomic()`, `select_for_update()` по партиям в порядке pk, повторы одной партии суммируются):

* каждая партия обязана существовать, иметь статус `ready` и `packages_available >= запрошено`;
* иначе `BatchNotAvailableError` со списком `.shortages` — **ни одна** партия не изменяется (всё или ничего);
* текст ошибки: `Недостаточно упаковок: партия SOL-2026-0003 («Solaris Vitamin D3 2000 IU») — нужно 50, доступно 30`;
  для партии не в статусе «готова»: `Партия SOL-2026-0004 не готова к продаже (статус: брак)`.

`release_packages`: увеличивает `packages_available`, но не больше `packages_count`; при превышении —
`PackageReleaseError`, изменений нет (последний рубеж против двойного возврата).
Им пользуются отмена заказа и **возврат продукции «вернуть в продажу»** (раздел 6.5).

### 5.4. `production/selectors.py` (только чтение)

```python
def sellable_batches() -> QuerySet[ProductionBatch]      # status == ready AND packages_available > 0, select_related("product")
def batches_in_production_count() -> int                 # status == in_production
def is_recipe_locked(product) -> bool                    # у продукта есть партия in_production
```

Список партий в форме заказа берётся **только** из `sellable_batches()`.

### 5.5. Правила рецептуры

Если `is_recipe_locked(product)` истинно — нельзя добавлять, менять и удалять `RecipeItem`.
Проверка обязана работать одинаково в view, форме, модели (`save()`/`delete()`) и в `TabularInline` Django Admin
(поднимается `RecipeLockedError`/`ValidationError` с текстом: «Нельзя изменить рецептуру: у продукта есть партия в производстве»).

### 5.6. Django Admin для партий

`status`, `packages_available`, `materials_consumed_at`, `batch_number` в админке — только для чтения.
Менять статус из админки допускается только через admin-actions, вызывающие `change_batch_status`.

---

## 6. Контракт заказов — `sales/services.py` (ПО КОНТРАКТУ)

### 6.1. Переходы статусов заказа

```
new ──► confirmed ──► shipped ──► paid
 │          │
 └──────────┴──► cancelled
```

Отмена из `shipped` и `paid` запрещена (AD-09). `cancelled` и `paid` — конечные статусы.
Любое нарушение схемы — `InvalidOrderTransitionError`.

### 6.2. Функции

```python
class OrderServiceError(Exception): ...     # str(exc) — русский текст
class InvalidOrderTransitionError(OrderServiceError): ...
class EmptyOrderError(OrderServiceError): ...      # в заказе нет позиций

def generate_order_number() -> str                 # «ORD-2026-0001», без дублей при одновременных запросах

def confirm_order(order_id: int) -> Order:
    """
    atomic + select_for_update() на заказ. Статус должен быть new, позиции — не пустые.
    reserve_packages([(item.batch_id, item.quantity) ...]) -> при BatchNotAvailableError ничего не меняется.
    Затем item.packages_reserved = item.quantity, order.status = confirmed.
    Повторное подтверждение невозможно (статус уже не new).
    """

def cancel_order(order_id: int) -> Order:
    """
    atomic + select_for_update().
    new:       status = cancelled (резервов нет, release не вызывается).
    confirmed: release_packages([(item.batch_id, item.packages_reserved) for item with packages_reserved > 0]);
               packages_reserved = 0; status = cancelled.
    Повторная отмена невозможна (статус уже cancelled) -> двойного возврата не бывает.
    """

def change_order_status(order_id: int, new_status: str) -> Order
    # единая точка для view: confirmed -> confirm_order, cancelled -> cancel_order,
    # shipped / paid -> только смена статуса по схеме 6.1 (склад не затрагивается)
```

### 6.3. Прочие правила

* Позиции (`OrderItem`) можно добавлять, менять и удалять только пока заказ в статусе `new`.
* Цена позиции копируется один раз при создании (`price = batch.product.price`) и дальше не меняется.
* В момент создания заказа упаковки **не резервируются** — резерв делается только при подтверждении (AD-10).
  Форма заранее предупреждает, если `quantity > packages_available`, но окончательная проверка — в `confirm_order`.
* Sales не меняет `ProductionBatch.status` и не пишет в `packages_available` — только через `reserve_packages`/`release_packages`.
* Sales не трогает склад сырья.

### 6.4. Показатели главной страницы (Dashboard, `sales:dashboard`) — AD-17

| Показатель | Определение |
|---|---|
| Число заказов за месяц | заказы с `created_at` в текущем календарном месяце, кроме `cancelled` |
| Выручка за месяц (нетто) | `Sum(quantity × price)` по позициям заказов месяца в статусах `confirmed`, `shipped`, `paid` **минус** сумма возвратов, оформленных в этом месяце (по `OrderReturn.created_at`, строки `OrderReturnItem.quantity × order_item.price`) |
| Топ-5 продуктов | за тот же месяц и те же статусы: сумма `quantity` по `batch__product` **минус** возвращённые упаковки этого продукта за месяц (по дате возврата); убывание, при равенстве — по названию |
| Возвраты за месяц (отдельная плитка) | число возвратов и их сумма за месяц (по `OrderReturn.created_at`) |
| Партий в производстве | `production.selectors.batches_in_production_count()` |
| Отгружено за месяц (отдельная плитка) | число и сумма заказов в статусе `shipped` за месяц (по `created_at`) |
| Оплачено за месяц (отдельная плитка) | число и сумма заказов в статусе `paid` за месяц |
| Видов сырья ниже минимума | `warehouse.selectors.low_stock_count()` |

Использовать `aggregate`/`annotate` с `F()`-выражениями и `DecimalField` как `output_field`.
Выручка и сумма покупок клиента считаются **нетто**: возврат уменьшает выручку периода, в котором он оформлен (так прошлые периоды не «переписываются»).
Выручка за месяц теоретически может быть отрицательной (возвратов больше продаж) — это не ошибка, показывается как есть.

### 6.5. Возвраты продукции — `sales/services.py` (AD-28)

Возврат — отдельная сущность; он **не меняет статус заказа** и не нарушает AD-09 (отмена отгруженного заказа по-прежнему запрещена).

```python
class ReturnNotAllowedError(OrderServiceError): ...   # заказ не в статусе shipped / paid
class InvalidReturnError(OrderServiceError): ...      # пустой возврат, неверные данные, позиция чужого заказа, повтор позиции, нет причины
class ReturnQuantityError(OrderServiceError): ...     # больше, чем осталось вернуть

def generate_return_number() -> str                   # «RET-2026-0001», без дублей при одновременных запросах

def returnable_quantity(order_item) -> int            # quantity - уже возвращено; selector, только чтение

def register_return(*, order_id: int, lines: list, registered_by, comment: str = "") -> OrderReturn:
    """
    lines — список (order_item_id: int, quantity: int, disposition: str, reason: str, reason_comment: str = "").
    Одна transaction.atomic(); select_for_update() на заказ и на его позиции (в порядке pk).
    Условия: статус заказа shipped или paid; список не пуст; позиции принадлежат этому заказу и не повторяются;
    quantity — целое > 0 и не больше returnable_quantity; disposition и reason — из допустимых; для reason=other нужен reason_comment.
    Любое нарушение -> соответствующее исключение, база не меняется (всё или ничего).
    Действия: создать OrderReturn (+ номер) и OrderReturnItem; для строк disposition=restock одним вызовом
    production.services.release_packages([(batch_id, сумма по партии), ...]) — упаковки возвращаются в остаток партии;
    для write_off остаток партии не меняется (упаковки списаны); создать ReturnNotification (6.6).
    Повторный возврат сверх проданного невозможен (проверка returnable_quantity под блокировкой + потолок release_packages).
    """
```

Правила: оформлять возврат могут Менеджер и Администратор (раздел 7). Форма возврата показывает по каждой позиции: продано, уже возвращено, можно вернуть; поле «сколько вернуть»
(0 — не возвращать), «что сделать» (по умолчанию «Вернуть в продажу»), причину и комментарий; есть кнопка «Вернуть всё» (заполняет все количества максимумом). Возврат **частичный по позициям** либо **весь заказ**
(все позиции полностью) — это один и тот же механизм. Деньги: сумма возврата фиксируется по цене продажи; её вычитают из выручки (6.4). Валюта — сумы.

### 6.6. Уведомление администратору о возврате

При успешной регистрации возврата (в той же транзакции, что и сам возврат) для **каждого активного суперпользователя** создаётся `ReturnNotification` с полным текстом (`message`),
который содержит все данные возврата: номер и дату; заказ (номер, статус) и клиента (название, тип, город, телефон); кто оформил (ФИО или логин); каждую позицию (продукт, партия, количество,
цена, сумма, решение «вернуть в продажу»/«списать», причина и комментарий); итого упаковок и сумма; сколько упаковок возвращено в продажу и сколько списано; общий комментарий.
Дополнительно (после фиксации транзакции, `transaction.on_commit`) то же письмо отправляется на `email` этих администраторов через `django.core.mail.send_mail(..., fail_silently=True)`;
по умолчанию `EMAIL_BACKEND` — консольный (письмо печатается в окно `runserver`), реальный SMTP настраивается в `.env` (`config/settings.py` готов, переменные `EMAIL_*`).
Ошибка отправки письма **не отменяет** возврат. Если активных суперпользователей нет — возврат оформляется, пользователю показывается предупреждение.

Страницы уведомлений (только для суперпользователя, остальным — 403): список (непрочитанные выделены), открытие уведомления отмечает его прочитанным, «Отметить все прочитанными».
В меню «Продажи» для администратора — пункт «Уведомления о возвратах» со счётчиком непрочитанных (через шаблонный тег `sales/templatetags/`, `base.html` не меняется).

### 6.7. Открытая витрина «Хиты продаж» (AD-29)

Единственная страница проекта, кроме входа, **доступная без авторизации**: `sales:showcase`, путь `showcase/` (`login_not_required`). Только чтение, только безопасные данные.

```python
# sales/selectors.py
def showcase_products(*, limit: int = 5, days: int = 90, now=None) -> list   # элементы: product, rank (1..), in_stock (bool)
```

Правила: продукты с `is_active=True`; рейтинг — упаковки, проданные за последние `days` дней (заказы `confirmed`/`shipped`/`paid` по `created_at`), **минус** возвращённые за тот же период; в рейтинге только продукты
с положительным результатом; порядок — убывание, при равенстве по названию; не больше `limit` (5). `in_stock` — есть ли у продукта партия из `production.selectors.sellable_batches()`.
Карточка: **изображение продукта обязательно** (если файла нет — аккуратная заглушка), название, категория, форма выпуска, краткое описание (до ~160 знаков), **цена в сумах** (`money`), метка «Хит продаж № N»,
отметка «В наличии». **Нельзя** показывать: количества, выручку, названия клиентов, номера партий и заказов, внутренние ссылки. Маркетинговая подача: заголовок и подзаголовок, сетка карточек (адаптивная),
для анонимного посетителя — шапка с названием компании и ссылкой «Вход для сотрудников»; пустое состояние — дружелюбный текст. Изображения отдаются через `MEDIA_URL`.

---

## 7. Роли и права доступа

Реализация — группы Django (`Кладовщик`, `Технолог`, `Менеджер`) + `is_superuser` для Администратора.
Код: `config/roles.py` (ГОТОВО, протестировано).

| Действие | Кладовщик | Технолог | Менеджер | Администратор | Любой вошедший |
|---|:-:|:-:|:-:|:-:|:-:|
| Просмотр любых страниц | ✔ | ✔ | ✔ | ✔ | ✔ |
| Склад: создание, правка, удаление (поставщики, сырьё, поступления) | ✔ | — | — | ✔ | — |
| Производство: категории, продукты, рецептуры, партии, смена статуса | — | ✔ | — | ✔ | — |
| Продажи: клиенты, заказы, смена статуса заказа | — | — | ✔ | ✔ | — |
| Возвраты: оформление | — | — | ✔ | ✔ | — |
| Возвраты: просмотр списка и карточки | ✔ | ✔ | ✔ | ✔ | ✔ |
| Уведомления о возвратах | — | — | — | ✔ (только суперпользователь) | — |
| Отчёт по продажам и экспорт Excel | ✔ | ✔ | ✔ | ✔ | ✔ (AD-24) |
| Витрина «Хиты продаж» (`sales:showcase`) | открыта **всем, без входа** (AD-29) | | | | |

Как применять:

```python
from config.roles import StorekeeperRequiredMixin, TechnologistRequiredMixin, SalesManagerRequiredMixin, role_required

class SupplierCreateView(StorekeeperRequiredMixin, CreateView): ...      # склад
class ProductCreateView(TechnologistRequiredMixin, CreateView): ...      # производство
class ClientCreateView(SalesManagerRequiredMixin, CreateView): ...       # продажи
```

Список/деталь — `LoginRequiredMixin` не нужен: вход требует `LoginRequiredMiddleware` на **всех** страницах автоматически.
Анонимный пользователь → редирект на `/accounts/login/?next=...`; вошедший без нужной роли → HTTP 403 (красивая страница `templates/403.html`).
**Единственное исключение** (кроме страницы входа) — витрина `sales:showcase`: её view помечается `login_not_required`
(`from django.contrib.auth.decorators import login_not_required`), как это сделано для входа в `config/urls.py`. Новые открытые страницы без решения Архитектора добавлять нельзя.
В шаблонах кнопки скрываются флагами `can_manage_warehouse`, `can_manage_production`, `can_manage_sales`.
Скрытие кнопки **не заменяет** проверку на сервере: каждая изменяющая view обязана иметь mixin/декоратор роли.

---

## 8. Маршруты (URL)

Корневой `config/urls.py` (ГОТОВО) уже подключает всё; другим разработчикам его трогать не нужно.

| Префикс | Приложение | Пространство имён |
|---|---|---|
| `/admin/` | Django Admin | `admin` |
| `/accounts/login/`, `/accounts/logout/` | вход / выход (POST) | `login`, `logout` (без namespace) |
| `/warehouse/` | warehouse | `warehouse` |
| `/production/` | production | `production` |
| `/` (корень) | sales | `sales` (в т.ч. `clients/`, `orders/`, `reports/`) |

**Обязательные имена маршрутов** (на них ссылаются другие приложения и `base.html`; реализуются владельцем приложения):

| Имя | Путь внутри приложения | Кто использует |
|---|---|---|
| `warehouse:material_list` | `""` | меню «Склад» (заготовка уже есть) |
| `warehouse:material_detail` (`pk`) | `materials/<pk>/` | рецептура продукта (production) |
| `production:product_list` | `""` | меню «Производство» (заготовка уже есть) |
| `production:product_detail` (`pk`) | `products/<pk>/` | карточки в заказах, главная |
| `production:batch_detail` (`pk`) | `batches/<pk>/` | позиции заказа (sales) |
| `sales:dashboard` | `""` | главная, `LOGIN_REDIRECT_URL`, логотип в меню |
| `sales:client_detail` (`pk`) | `clients/<pk>/` | — |
| `sales:order_detail` (`pk`) | `orders/<pk>/` | — |
| `sales:showcase` | `showcase/` | **открытая** витрина; ссылка со страницы входа (`templates/registration/login.html`, готова: ссылка появится сама, когда маршрут существует) |
| `sales:return_detail` (`pk`) | `returns/<pk>/` | уведомления, карточка заказа |

Рекомендуемые имена возвратов и уведомлений: `return_list` (`returns/`), `return_create` (`orders/<pk>/return/`), `return_detail`, `notification_list` (`notifications/`), `notification_read` (`notifications/<pk>/read/`, POST), `notification_read_all` (`notifications/read-all/`, POST).
Остальные маршруты приложение называет само, в стиле `<модель>_list|detail|create|update|delete`
(например `supplier_create`, `recipeitem_create`, `order_print`), внутри своего namespace.

**Заготовки:** `warehouse/urls.py`, `production/urls.py`, `sales/urls.py` сейчас содержат один маршрут-заглушку
(страница «раздел в разработке»). Владелец приложения **заменяет файл целиком**, сохранив `app_name` и обязательные имена из таблицы.

---

## 9. Шаблоны и интерфейс

Язык интерфейса — русский; код, имена, комментарии — английский.

* Все страницы наследуют `{% extends "base.html" %}`. Блоки: `title`, `extra_head`, `page_header`, `content`, `extra_js`.
* Шаблоны приложения лежат в `<app>/templates/<app>/…` (с повторением имени папки!), статика — `<app>/static/<app>/…`.
* **Меню:** выпадающие списки «Склад», «Производство», «Продажи» наполняются включаемыми файлами
  `<app>/templates/<app>/_nav_items.html` (принадлежат приложению). Это единственный способ добавить пункты меню без правки `base.html`.
  Формат: `<li><a class="dropdown-item" href="{% url '…' %}">Название</a></li>`.
* **Сообщения:** `django.contrib.messages` (`messages.success/error/warning`); уровни уже окрашены под Bootstrap.
* **Пагинация:** `paginate_by = settings.PAGINATE_BY` (10) и `{% include "includes/pagination.html" %}`; сохраняет параметры поиска и фильтров.
* **Удаление:** `template_name = "confirm_delete.html"` (общая страница подтверждения). Опасные кнопки/формы —
  атрибут `data-confirm="Вы уверены?"` (подключён в `static/js/solaris.js`).
* **Формы:** `class MyForm(BootstrapFormMixin, forms.ModelForm)` из `config.forms` — единый вид полей и подсветка ошибок.
  Поля в шаблоне выводит общий компонент `{% include "includes/form_fields.html" %}` (форма берётся из переменной `form`):
  подписи, звёздочка у обязательных полей, подсказки, ошибки полей и общие ошибки формы. Файл принадлежит Архитектору
  (`templates/includes/form_fields.html`); вручную перебирать поля формы в шаблонах не нужно.
  Пример готовой страницы формы — `warehouse/templates/warehouse/form_page.html`.
* **Фильтры шаблонов** (`{% load solaris_tags %}`): `{{ price|money }}` → «1 234,50 сум» (продажи); `{{ price|usd }}` → «$1 234,50» (закупка сырья); `{{ qty|qty }}` → «12,5»;
  `{% url_replace page=2 %}`; `{{ d|get_item:key }}`.
* **Цвета статусов** — по таблицам разделов 3.2 и 3.3 (классы Bootstrap `text-bg-<цвет>`).
* **Низкий остаток** — класс строки `table-danger`.
* **Сумма и доллары:** `{{ receipt.total_usd|usd }}`, `{{ receipt.total_uzs|money }}`; число без лишних нулей — `{{ qty|qty }}`.
  Тысячи в этих фильтрах разделены неразрывным пробелом (`\u00a0`) — в тестах ищите текст с ним.
* **Печать накладной** — отдельный шаблон без меню; классы `.no-print` скрывают элементы при печати (CSS готов).

---

## 10. Миграции

Правила: каждое приложение создаёт и хранит **только свои** миграции; чужие миграции не редактируются и не удаляются.

| Приложение | Первая миграция | Зависит от |
|---|---|---|
| warehouse | `0001_initial` (будет передана вместе с `main`) | `AUTH_USER_MODEL` |
| production | `0001_initial` | `("warehouse", "0001_initial")` и `AUTH_USER_MODEL` |
| sales | `0001_initial` | `("production", "0001_initial")` и `AUTH_USER_MODEL` |

`makemigrations` расставляет такие зависимости сам, если FK написаны строкой. Перед отправкой Pull Request обязателен прогон
`python manage.py makemigrations --check --dry-run` (должно быть «No changes detected») и `python manage.py migrate` на **чистой** базе PostgreSQL.
Менять модели чужого приложения нельзя: нужное изменение просят через архитектора.

---

## 11. Данные для seed-команд

Команды запускаются строго в порядке: `create_roles` → `create_demo_users` → `seed_warehouse` → `seed_production` → `seed_sales`.
Все seed-команды **идемпотентны**: повторный запуск не создаёт дублей (`get_or_create` по уникальному имени).
Пользователь для полей `created_by`/`manager`/`received_by`: `config.seed_utils.get_seed_user("technologist" | "manager" | "storekeeper")`.

### 11.1. `seed_warehouse` (Архитектор): 5 поставщиков, 15 видов сырья, по одному поступлению на каждое сырьё

Поступления создаются через `warehouse.services.receive_material` (цена в USD, курс — условный, например 12 600 сум за 1 USD). Остаток каждого сырья — не менее 100 единиц
(у «Упаковочные флаконы» — не менее 5000 шт), чтобы демонстрационные партии могли быть запущены. Состояние «ниже минимума» задаётся
значением `min_quantity` выше остатка минимум у 3 видов сырья; у минимум 3 поступлений `expiry_date` попадает в ближайшие 30 дней.

Канонический список сырья (названия **неизменны**, `seed_production` ссылается на них по имени; список лежит также в
`warehouse/seed_data.py`, константа `RAW_MATERIAL_NAMES`):

| № | Название | Единица |
|---|---|---|
| 1 | Аскорбиновая кислота (витамин C) | кг |
| 2 | Холекальциферол (витамин D3) | г |
| 3 | Магния цитрат | кг |
| 4 | Магния оксид | кг |
| 5 | Рыбий жир (омега-3) | л |
| 6 | Цинка глюконат | кг |
| 7 | Цианокобаламин (витамин B12) | г |
| 8 | Фолиевая кислота | г |
| 9 | Биотин | г |
| 10 | Кальция карбонат | кг |
| 11 | Железа фумарат | кг |
| 12 | Желатин (капсулы) | кг |
| 13 | Микрокристаллическая целлюлоза | кг |
| 14 | Сорбитол | кг |
| 15 | Упаковочные флаконы | шт |

### 11.2. `seed_production` (Production Developer)

4 категории, 10 продуктов с рецептурами из сырья **только** из таблицы 11.1. Если сырья нет в базе — команда завершается
понятным сообщением «Сначала выполните: python manage.py seed_warehouse». Дополнительно (нужно для seed_sales и сквозной проверки)
создаёт демонстрационные партии **через `change_batch_status`**, а не прямой записью: не менее 6 партий «готова»
(`packages_available > 0`), по одной в статусах «запланирована», «в производстве», «на контроле качества», «брак».
Если какую-то партию запустить не удалось из-за нехватки сырья — предупреждение в консоль, а не падение.
**Изображения (AD-29):** у каждого из 10 продуктов должна быть картинка. Команда генерирует их сама через Pillow (аккуратное изображение: фон цвета категории и название продукта, 600×600, JPEG/PNG),
сохраняет через `product.image.save(...)` в `MEDIA_ROOT/products/` и **не перезаписывает** уже загруженные картинки. Каталог `media/` в Git не попадает.

### 11.3. `seed_sales` (Sales Developer)

10 клиентов и 15 заказов в разных статусах; смены статусов — через `sales.services`. Если нет партий в статусе «готова» —
сообщение «Сначала выполните: python manage.py seed_production». Чтобы Dashboard не был пустым, `created_at` части заказов
выставляется в текущий месяц (`Order.objects.filter(pk=…).update(created_at=…)`).
Дополнительно (AD-28): **не менее 3 возвратов** через `register_return` — частичный (часть позиций, «вернуть в продажу»), по заказу целиком, и один со списанием («списать»); создаются и уведомления
администратору. Повторный запуск возвраты не дублирует. Для витрины (AD-29) продаж за последние 90 дней должно хватать минимум на 5 разных продуктов.

---

## 12. Тестирование (обязательные минимумы)

* Только PostgreSQL (`TestCase`; для проверки конкурентности — `TransactionTestCase` с потоками). SQLite запрещён.
* Роли в тестах: `from config.roles import ensure_roles` в `setUp`.
* Нельзя заявлять «тесты прошли», не запустив: вывод `python manage.py test` с итогом (`Ran N tests … OK`) входит в
  `docs/<APP>_TEST_REPORT.md`.
* Перечни обязательных проверок — в промптах `AI_PROMPT_PRODUCTION.md` и `AI_PROMPT_SALES.md` (по разделу 16 исходной постановки).

---

## 13. Зависимости (requirements.txt)

Владелец — Архитектор. Нужна новая библиотека — запрос архитектору: название, версия, назначение, причина, альтернативы.
Текущий набор (проверен установкой и тестами): `Django==5.2.19`, `psycopg2-binary==2.9.13`, `python-dotenv==1.2.4`,
`openpyxl==3.1.5`, `Pillow==12.3.0`.
