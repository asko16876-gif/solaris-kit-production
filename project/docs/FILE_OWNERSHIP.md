# Карта владения файлами

> **Принцип: один файл — один ответственный владелец.** Это главная защита от конфликтов при слиянии (merge).
> Если файла нет в «своей» колонке — вы его не меняете. Нужно изменение — пишете запрос архитектору (раздел 5).

---

## 1. Архитектор (ИИ № 1)

| Файл / папка | Состояние |
|---|---|
| `config/` — `settings.py`, `urls.py`, `roles.py`, `forms.py`, `context_processors.py`, `seed_utils.py`, `views.py`, `templatetags/`, `management/commands/` (`create_roles`, `create_demo_users`), `tests.py`, `wsgi.py`, `asgi.py` | готово |
| `manage.py`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md` | готово |
| `templates/` — `base.html`, `403.html`, `404.html`, `placeholder.html`, `confirm_delete.html`, `registration/login.html`, `includes/pagination.html` | готово |
| `static/` (общие `css/solaris.css`, `js/solaris.js`) | готово |
| `warehouse/` — всё приложение целиком (модели, миграции, формы, views, urls, admin, services, selectors, seed_data, шаблоны, static, команды, тесты) | заготовка; полная реализация — следующий этап |
| `docs/REPOSITORY_AUDIT.md`, `ARCHITECTURE.md`, `INTEGRATION_CONTRACTS.md`, `FILE_OWNERSHIP.md`, `ARCHITECTURAL_DECISIONS.md`, `INTEGRATION_TEST_PLAN.md`, `INTEGRATION_GUIDE.md`, `BEGINNER_GIT_GUIDE.md`, `AI_PROMPT_PRODUCTION.md`, `AI_PROMPT_SALES.md` | часть готова |

## 2. Production Developer (ИИ № 2)

Единственная папка записи — `production/`:

| Файл / папка | Примечание |
|---|---|
| `production/models.py`, `views.py`, `forms.py`, `urls.py`, `admin.py`, `services.py`, `selectors.py`, `apps.py` | заменяют заготовки |
| `production/migrations/` | своя цепочка, зависит от `warehouse.0001_initial` |
| `production/management/commands/` | `seed_production` |
| `production/templates/production/` | включая `_nav_items.html` (меню «Производство») |
| `production/static/production/` | по необходимости |
| `production/tests.py` или `production/tests/` | |
| `docs/PRODUCTION_DEVELOPER_GUIDE.md`, `PRODUCTION_TEST_REPORT.md`, `PRODUCTION_MIGRATION_NOTES.md`, `PRODUCTION_FILE_MANIFEST.md`, `PRODUCTION_PULL_REQUEST.md` | |

## 3. Sales Developer (ИИ № 3)

Единственная папка записи — `sales/`:

| Файл / папка | Примечание |
|---|---|
| `sales/models.py`, `views.py`, `forms.py`, `urls.py`, `admin.py`, `services.py`, `selectors.py`, `apps.py` | заменяют заготовки |
| `sales/migrations/` | зависит от `production.0001_initial` |
| `sales/management/commands/` | `seed_sales` |
| `sales/templates/sales/` | включая `_nav_items.html` (меню «Продажи») и главную страницу |
| `sales/static/sales/` | по необходимости |
| `sales/tests.py` или `sales/tests/` | |
| `docs/SALES_DEVELOPER_GUIDE.md`, `SALES_TEST_REPORT.md`, `SALES_MIGRATION_NOTES.md`, `SALES_FILE_MANIFEST.md`, `SALES_PULL_REQUEST.md` | |

## 4. Запрещено менять Production и Sales разработчикам

* `config/` (в том числе `settings.py`, `urls.py`);
* `manage.py`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md`;
* `templates/` (в том числе `base.html`) и общая `static/`;
* `warehouse/` (в том числе `models.py` и `migrations/`);
* файлы чужого приложения (Sales не трогает `production/`, Production не трогает `sales/`);
* любые документы `docs/`, не перечисленные в вашем разделе;
* чужие миграции — ни править, ни удалять, ни «пересоздавать».

В итоговый ZIP **не включаются** изменённые копии этих файлов. Если в архиве оказался чужой файл — архив будет отклонён.

Разрешено **читать** и **импортировать** чужой код строго по таблице импортов из `docs/INTEGRATION_CONTRACTS.md`, раздел 1.

## 5. Как просить изменение чужого или общего файла

Пишете архитектору сообщение по шаблону. Архитектор принимает решение и сам вносит изменение.

```
ЗАПРОС АРХИТЕКТОРУ
1. Файл:                 (например, config/settings.py)
2. Причина:              (что не получается сделать без изменения)
3. Предлагаемое изменение: (точный текст или описание строки)
4. Влияние на другие приложения:
5. Возможные риски:
```

Для новой библиотеки в запросе дополнительно: название, версия, назначение, причина необходимости, альтернативы.

## 6. Проверка перед отправкой Pull Request

Откройте вкладку **Files changed** в Pull Request. Все пути должны начинаться с `production/` (или `sales/`)
либо быть файлами `docs/<ПРЕФИКС>_*.md` вашего приложения. Любой другой путь — ошибка; уберите его до отправки.

В командной строке то же проверяет команда (PowerShell, из корня проекта):

```powershell
git diff --name-only origin/main
```

В выводе не должно быть ничего, кроме файлов ваших папок и ваших документов `docs/`.
