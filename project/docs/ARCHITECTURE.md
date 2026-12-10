# Архитектура Solaris

Solaris — внутренняя веб-система производства витаминов и БАДов. Бизнес-цепочка:
**Поставщики → Сырьё → Склад → Рецептуры → Производство → Готовая продукция → Клиенты → Заказы → Продажи → Отчётность.**

Стек (по ТЗ): Python 3.11+, Django 5.2, **только PostgreSQL**, Django Templates + Bootstrap 5 (CDN), `.env`, openpyxl, Pillow.
Запрещено: React/Vue, Docker, Nginx, Gunicorn, Redis, Celery, SQLite. Запуск: `python manage.py runserver`.

Точные модели и сервисы — в `INTEGRATION_CONTRACTS.md`; кто какие файлы меняет — в `FILE_OWNERSHIP.md`;
спорные места — в `ARCHITECTURAL_DECISIONS.md`.

---

## 1. Структура проекта

```text
Team_dj_project/
├── config/                 # общая часть (владелец: Архитектор)
│   ├── settings.py         #   настройки; всё секретное — из .env
│   ├── urls.py             #   корневые маршруты: заранее подключены все три приложения
│   ├── roles.py            #   группы, миксины, декоратор role_required
│   ├── forms.py            #   BootstrapFormMixin
│   ├── context_processors.py  # флаги can_manage_* для шаблонов
│   ├── seed_utils.py       #   пользователь для seed-команд
│   ├── templatetags/solaris_tags.py  # money, qty, url_replace, get_item
│   ├── management/commands/  # create_roles, create_demo_users
│   └── tests.py            #   29 тестов основы
├── warehouse/              # склад (Архитектор)
├── production/             # продукция и партии (Production Developer)
├── sales/                  # клиенты, заказы, отчёты, главная (Sales Developer)
├── templates/              # base.html, вход, 403/404, подтверждение удаления, пагинация
├── static/                 # общие css/js
├── media/                  # загрузки (в Git не попадает)
├── docs/                   # документация
├── .env.example  .gitignore  requirements.txt  README.md  manage.py
```

Структура соответствует примерной схеме из ТЗ; добавлены только `config/*`-помощники и `docs/`.

## 2. Приложения и зависимости

```mermaid
flowchart LR
    config[config<br/>роли, шаблоны, настройки]
    warehouse[warehouse<br/>сырьё и склад]
    production[production<br/>продукты и партии]
    sales[sales<br/>клиенты, заказы, отчёты]

    warehouse --> config
    production --> warehouse
    production --> config
    sales --> production
    sales -. "только selectors" .-> warehouse
    sales --> config
```

Стрелка «A → B» значит «A импортирует B». Обратных стрелок нет, поэтому циклических импортов быть не может.

## 3. Слои внутри каждого приложения

```text
urls.py  →  views.py  →  forms.py
                │
                ▼
          services.py   ← вся бизнес-логика, изменяющая данные (транзакции, блокировки)
          selectors.py  ← чтение для других приложений
                │
                ▼
            models.py   ← поля, ограничения БД, валидация
```

* **views** — только HTTP: проверка роли, форма, вызов сервиса, сообщение пользователю.
* **services** — операции с данными в `transaction.atomic()`; ошибки — собственные исключения с русским текстом.
* **selectors** — запросы «только чтение», которые используют другие приложения (чтобы не копировать условия).

## 4. Схема базы данных

```mermaid
erDiagram
    SUPPLIER ||--o{ RAWMATERIAL : "основной поставщик"
    SUPPLIER ||--o{ MATERIALRECEIPT : "поставил"
    RAWMATERIAL ||--o{ MATERIALRECEIPT : "поступления"
    RAWMATERIAL ||--o{ MATERIALCONSUMPTIONLINE : "списания"
    MATERIALCONSUMPTION ||--|{ MATERIALCONSUMPTIONLINE : "строки"
    USER ||--o{ MATERIALRECEIPT : received_by

    CATEGORY ||--o{ PRODUCT : "содержит"
    PRODUCT ||--o{ RECIPEITEM : "рецептура"
    RAWMATERIAL ||--o{ RECIPEITEM : "входит в"
    PRODUCT ||--o{ PRODUCTIONBATCH : "партии"
    USER ||--o{ PRODUCTIONBATCH : created_by

    CLIENT ||--o{ ORDER : "заказы"
    USER ||--o{ ORDER : manager
    ORDER ||--|{ ORDERITEM : "позиции"
    PRODUCTIONBATCH ||--o{ ORDERITEM : "продана из партии"

    SUPPLIER { string name UK
        string country
        bool is_active }
    RAWMATERIAL { string name UK
        string unit
        decimal quantity_in_stock
        decimal min_quantity }
    MATERIALRECEIPT { decimal quantity
        decimal price_per_unit
        date received_at
        date expiry_date }
    MATERIALCONSUMPTION { string reference UK }
    PRODUCT { string name UK
        string form
        int units_per_package
        decimal price
        bool is_active }
    RECIPEITEM { decimal quantity_per_package }
    PRODUCTIONBATCH { string batch_number UK
        int packages_count
        int packages_available
        string status }
    CLIENT { string name
        string client_type
        string city }
    ORDER { string order_number UK
        string status }
    ORDERITEM { int quantity
        decimal price
        int packages_reserved }
```

## 5. Ключевые сквозные операции

### 5.1. Запуск партии в производство (списание сырья)

```mermaid
sequenceDiagram
    participant V as production.views
    participant PS as production.services
    participant WS as warehouse.services
    participant DB as PostgreSQL
    V->>PS: change_batch_status(batch_id, in_production)
    PS->>DB: BEGIN, затем SELECT … FOR UPDATE (партия)
    PS->>PS: проверка перехода и рецептуры
    PS->>WS: consume_materials(requirements, reference)
    WS->>DB: SELECT … FOR UPDATE (всё сырьё по порядку pk)
    alt хватает всего
        WS->>DB: уменьшить остатки + журнал списания
        PS->>DB: status = in_production, materials_consumed_at
        PS-->>V: партия, COMMIT
    else не хватает хотя бы одного
        WS-->>PS: InsufficientStockError («Недостаточно сырья: …»)
        PS-->>V: ошибка, ROLLBACK (ничего не изменено)
    end
```

### 5.2. Подтверждение и отмена заказа

* `confirm_order` блокирует заказ, затем вызывает `production.reserve_packages` для **всех** позиций сразу: «всё или ничего»;
  после успеха записывает `OrderItem.packages_reserved` и статус.
* `cancel_order` возвращает через `release_packages` ровно `packages_reserved` и обнуляет его; повторная отмена невозможна,
  потому что статус уже `cancelled`.
* Отгруженные и оплаченные заказы не отменяются (AD-09).

### 5.3. Защита от гонок и повторов

| Угроза | Защита |
|---|---|
| Два пользователя списывают одно сырьё одновременно | `select_for_update()` на строки `RawMaterial`, единый порядок блокировки по `pk` |
| Частичное списание | всё внутри `transaction.atomic()`; проверка всех материалов до первой записи |
| Повторное списание партии | статусная машина + `materials_consumed_at` + уникальный `reference` в журнале |
| Двойной возврат упаковок при отмене | статус `cancelled` необратим + `packages_reserved` обнуляется + ограничение `packages_available ≤ packages_count` |
| Отрицательный остаток | `CHECK`-ограничения в БД + проверка в сервисе |
| Дубли номеров партий / заказов | `unique` + генерация в транзакции |

## 6. Безопасность и доступ

* Все страницы, кроме `/accounts/login/`, закрыты `LoginRequiredMiddleware`. Выход — только POST (форма с CSRF).
* Роли — группы Django; проверка на сервере через миксины, кнопки в шаблонах дополнительно скрываются.
* Секреты (`SECRET_KEY`, пароль БД) — только в `.env`; в коде их нет, `.env` в `.gitignore`. Без `SECRET_KEY` проект не стартует (понятная ошибка).
* `DEBUG` по умолчанию выключен; демо-пользователи создаются только при `DEBUG=True`.

## 7. Что проверено на данный момент

На временном PostgreSQL 16 выполнены: `manage.py check` (0 замечаний), `makemigrations --check`, `migrate`,
`manage.py test config` — **29 тестов, все пройдены**; живая проверка запущенного сервера: анонимный пользователь перенаправляется на вход,
вход проходит, главная и разделы открываются, статика отдаётся, обычному пользователю админка недоступна.
Приложения `warehouse`, `production`, `sales` пока содержат только заготовки (модели и бизнес-логика — по контракту).
