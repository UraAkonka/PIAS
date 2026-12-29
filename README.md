# ИАС компании по сборке ПК под заказ

Курсовой проект: информационно-аналитическая система (ИАС) компании по сборке ПК под заказ.
Проект расположен в `C:\Users\lebzy\OneDrive\Desktop\ias-pc`.

Система реализована как набор микросервисов на **Python 3.12 / FastAPI**, с **PostgreSQL**,
**RabbitMQ** (события + outbox/inbox/DLQ), **React + TypeScript** фронтендом,
**NGINX**-шлюзом, а также конфигурацией **Docker Compose / Kubernetes** и **Prometheus/Grafana**.

---

## 1. Быстрый запуск (Windows, без Docker)

Предварительно должны быть установлены PostgreSQL 16 и RabbitMQ (бинарники лежат в
`tools\runtime`), Python-окружение — `backend\.venv`.

**Запуск всего стенда одной командой** (PowerShell, лучше от администратора — чтобы
остановить ранее запущенные процессы):

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-all.ps1
```

Скрипт поднимает:
- PostgreSQL (порт **5433**, кластер `tools\runtime\pgdata2`);
- RabbitMQ (порт **5672**);
- 8 микросервисов на портах **8001–8008**;
- NGINX (шлюз **:80**, SPA **:8090**).

**Откройте в браузере:** `http://127.0.0.1:8090`

На странице входа выберите роль кнопкой (демо-вход, без Keycloak):
Клиент / Менеджер / Снабжение / Инженер / Руководство / Администратор.

> Если нужно поднять только БД:
> ```powershell
> $rt = "C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\runtime"
> & "$rt\pgsql\bin\pg_ctl.exe" start -D "$rt\pgdata2" -l "$rt\pg.log" -o "-p 5433 -c listen_addresses=127.0.0.1"
> ```
> Подключение: host `127.0.0.1`, port `5433`, пользователь `ias` (или `postgres` / `ias-pg`).

---

## 2. Архитектура

| Сервис | Код | Порт | База данных | Назначение |
|---|---|---|---|---|
| AC-01 Каталог | `backend/services/catalog` | 8001 | `catalog` | Комплектующие, версии цен, правила совместимости |
| AC-02 Склад и снабжение | `backend/services/inventory` | 8002 | `inventory` | Поставки, остатки, резервирование, списание |
| AC-03 Клиенты | `backend/services/customers` | 8003 | `customers` | Клиенты и заявки |
| AC-04 Конфигуратор | `backend/services/configurator` | 8004 | `configurator` | Проверка совместимости, версии спецификаций, цена |
| AC-05 Заказы и сделки | `backend/services/orders` | 8005 | `orders` | Жизненный цикл заказа, сделки, выдача |
| AC-06 Сборка | `backend/services/assembly` | 8006 | `assembly` | Задания сборки, тесты, протоколы |
| AC-07 Аналитика | `backend/services/analytics` | 8007 | `analytics` | Звёздная схема, ETL из событий, KPI-01..KPI-08, GraphQL |
| AC-09 Аудит | `backend/services/audit` | 8008 | `audit` | Журнал аудита (append-only) |
| Фронтенд | `frontend` | 8090 | — | React 18 + TypeScript + Vite |
| API-шлюз | `tools/nginx-windows.conf` | 80 | — | Маршрутизация `/api/v1/*` и SPA |

Общий код сервисов: `backend/common/ias_common` (настройки, БД, авторизация/RBAC,
события, outbox/inbox, RabbitMQ-брокер, метрики Prometheus, обработка ошибок).

Основные особенности:
- **Отдельная БД на сервис** (роли `ias_catalog`, `ias_inventory`, …; пароль `ias-pg`).
- **События** через RabbitMQ: `RequestCreated`, `StockChanged`, `OrderConfirmed`,
  `AssemblyStarted`, `AssemblyCompleted`, `OrderCompleted`, `AuditEvent`,
  `OrderCompensationRequested`. Схема — outbox (транзакционная запись события) →
  relay → брокер → inbox (дедупликация) → DLQ после 5 попыток.
- **RBAC**: роли `client`, `manager`, `supply`, `engineer`, `management`, `admin`;
  проверка роли + принадлежности объекта; отказы 401/403 пишутся в аудит.
- **Миграции** Alembic в каждом сервисе (`migrations/versions/`).
- **Метрики** `/metrics` в каждом сервисе (Prometheus), проверки `/healthz`, `/readyz`.

---

## 2.1. Конфигурации пользователей

Сохранённые конфигурации хранятся в AC-04 (таблица `configurations`) и привязаны к заявке
(`request_id`) с номером версии. На странице «Конфигуратор ПК» при выборе заявки
отображается таблица **«Сохранённые конфигурации заявки»** (версия, статус, сумма, дата,
состав) — их можно просмотреть, согласовать и оформить заказ даже после перезагрузки
страницы.

## 2.2. Кто конфигурирует и как заказ попадает в сборку

- **Клиент собрал конфигурацию сам** (сохранил в «Конфигураторе ПК») — она автоматически
  согласуется и оформляется в заказ (`POST /internal/v1/orders/from-configuration`):
  заказ получает статус `CONFIRMED`, резерв списывается с остатков, а сервис сборки
  получает задание (`PENDING`) — инженер сразу видит его на странице «Сборка и тесты».
- **Клиент оставил только заявку с бюджетом** (без конфигурации) — менеджер сам собирает
  конфигурацию, согласует и оформляет заказ (кнопки «Согласовать» и «Оформить заказ»).
- Менеджер также может сам собрать конфигурацию по чужой заявке — тогда она остаётся
  `DRAFT` до согласования.

## 2.3. Рабочее место инженера-сборщика

На странице «Сборка и тесты» инженер видит список заданий (заказ, статус, инженер, даты,
число попыток тестов, фильтр по статусу) и может **открыть задание**:
- состав сборки — таблица комплектующих (категория, SKU, наименование, количество);
- статусы: `PENDING` («Ожидает») → кнопка **«Начать сборку»** → `IN_PROGRESS`,
  затем фиксация тестов → `DONE` (успех) / `FAILED` (неуспех, заказ `READY` не получает);
- протоколы тестирования и форма фиксации тестов.

Аналитика для инженера показывает блок «Сборка и тестирование» (отчёт AC-07 по
событиям `AssemblyStarted` / `AssemblyCompleted`) и обновляется автоматически.

## 2.4. Простой номер заказа

Заказ получает последовательный номер вида **001, 002, 003…** (уникален, формат `%03d`).
Номер сохраняется в `orders.number`, передаётся в `OrderConfirmed` и отображается:
- в списке и карточке заказа («Заказы и сделки»);
- в задании сборки («Сборка и тесты», инженер);
- в сообщении об автоматическом оформлении заказа;
- в журнале аудита (детали `number` для действий `order.*`).

Существующие заказы перенумерованы скриптом `tools\renumber_orders.py`.

Номер заказа также отображается в таблице **«Заявки»** (колонка «№ заказа» — заявка ↔ заказ).
Клиент видит заказы по своим заявкам (фильтр по `request_id` собственных заявок).

## 2.5. Кнопки конфигуратора и роль инженера

- **Клиент** в «Конфигураторе ПК» не видит кнопку «Сохранить конфигурацию» — вместо неё
  одна кнопка **«Оформить заказ»**: конфигурация сохраняется, сразу согласуется и
  оформляется заказ, инженер получает задание сборки.
- **Заявка только с суммой (без конфигурации)**: инженер видит такие заявки (статус `NEW`)
  на странице «Заявки» и может нажать **«Сконфигурировать»** — собирает ПК в конфигураторе,
  и после сохранения заказ сразу уходит в сборку (номер заказа присваивается как 001, 002…).
- **Менеджер/админ**: по-прежнему «Сохранить конфигурацию» → `DRAFT` → «Согласовать» →
  «Оформить заказ».

## 2.6. Отмена заказа и задание сборки

При отмене заказа (`POST /api/v1/orders/{id}/cancel`) сервис заказов публикует событие
`OrderCancelled`. Сервис сборки (AC-06) по этому событию удаляет задание сборки этого
заказа — оно исчезает со страницы «Сборка и тесты». Резерв комплектующих при этом
освобождается.

## 2.7. Фильтр «Актуальные заказы»

На вкладках «Заявки», «Конфигуратор ПК», «Заказы и сделки», «Сборка и тесты» есть кнопка
**«Актуальные заказы»** (включена по умолчанию): она скрывает выполненные (`COMPLETED`/`DONE`)
и отменённые (`CANCELLED`/`FAILED`) заказы/задания, оставляя только текущие. Повторное
нажатие показывает все.

## 2.8. Статус заявки и заказ от имени клиента

- Статус заявки `CONFIGURED` («Сконфигурирована») убран: остались `NEW`, `ORDERED`, `CANCELLED`.
- Конфигуратор открывается из заявки (`/configurator?request=<id>`), все дальнейшие действия
  идут внутри заявки: после оформления заказа заявка переходит в `ORDERED`, инженер больше
  не видит её в списке новых.
- Если конфигурацию собрал инженер, заказ всё равно оформляется **от имени клиента-владельца
  заявки**: `orders.created_by` = автор заявки (клиент), `manager_id` = инженер, который
  сконфигурировал. Заказ получает номер 001, 002… и сразу уходит в сборку.

## 3. Аналитика через GraphQL

Сервис **AC-07** отдаёт все отчёты дашборда одним GraphQL-запросом:
`POST /api/v1/graphql` (напрямую: `http://127.0.0.1:8007/api/v1/graphql`).

```graphql
query {
  kpi { conversionPercent averageOrderValue grossMarginPercent avgAssemblyMinutes testSuccessPercent onTimePercent shortagePercent }
  sales { revenue cost ordersCompleted byDay { dateKey revenue orders } }
  stock { items { sku onHand reserved available } }
  demand { byCategory { category qty revenue } }
  assembly { jobsTotal testedJobs passedJobs }
}
```

Пример из PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8007/api/v1/graphql -ContentType "application/json" `
  -Headers @{ "X-Debug-User"="manager"; "X-Debug-Roles"="manager" } `
  -Body '{"query":"{ kpi { conversionPercent averageOrderValue } }"}'
```

- Доступ: `manager`, `management`, `admin` (для `client` — 403).
- Страница «Аналитика» во фронтенде использует GraphQL с фолбэком на REST.

---

## 4. Демонстрационные скрипты (для защиты)

Скрипты лежат в `tools/` и пишут отчёты в `docs/`.

**a) Проверка сервисов, RBAC, событий и GraphQL:**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\demo_services_check.py
```
Что показывает: `/healthz`, `/readyz`, `/metrics` всех 8 сервисов; ролевую модель
(401/403/200); закрытость `/internal/*`; рост outbox после создания заявки; ответ GraphQL.
Результат: `docs\demo_services_result.txt`.

**a2) Заполнение склада на 1000 позиций (каталог + остатки):**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\fill_stock_1000.py
```
Создаёт 1000 комплектующих в каталоге (8 категорий) и приходует их на склад через поставки.
Результат: `docs\fill_stock_result.txt`. Скрипт идемпотентен по SKU (повторный запуск ничего не дублирует).

**a3) Пополнение остатков до целевого уровня (20 шт. по каждой позиции):**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\restock_to_target.py
```
Идемпотентно: доливает только недостающее до 20 шт. Результат: `docs\restock_result.txt`.

**a4) Реалистичные названия комплектующих:**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\rename_components_real.py
```
Заменяет сгенерированные названия («DeepCool case #626») на реальные модели товаров
(AMD Ryzen, ASUS PRIME, Kingston FURY, Palit RTX, DeepCool CC560 и т.д.).
Результат: `docs\rename_result.txt`.

**a5) Согласование характеристик с названиями моделей:**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\fix_specs_by_name.py
```
Пересчитывает specs (сокет, тип памяти, мощность БП, длина видеокарты и т.д.) по названию
реальной модели — после переименования характеристики больше не расходятся с названием.
Результат: `docs\fix_specs_result.txt`.

**b) Полный сценарий жизни заказа:**

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\demo_scenario.py
```
Проходит путь: каталог → заявка → конфигурация → согласование → заказ (OrderConfirmed) →
задание сборки из RabbitMQ → сборка и тесты (AssemblyCompleted) → READY → выдача
(OrderCompleted, списание) → сделка → KPI (REST и GraphQL) → аудит.
Результат: `docs\demo_scenario_result.txt`.

> Для повторного прогона сценария остатки на складе должны быть достаточными
> (демо-заказы списывают комплектующие). При нехватке заказ отменяется с причиной
> `INSUFFICIENT_STOCK` — это штатное поведение компенсации.

---

## 5. Тесты

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe -m pytest C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\tests -q
```
Ожидается: **40 passed** (приёмочные T-01..T-07 на SQLite + smoke-тесты всех сервисов,
включая тест GraphQL-схемы аналитики).

---

## 6. Авторизация и регистрация

**Страница входа** (`http://127.0.0.1:8090/login`) имеет вкладки:
- **Вход** — логин и пароль. Демо-пользователи: `client1`, `manager`, `supply`, `engineer`,
  `director`, `admin` (пароль = логин);
- **Регистрация** — новый клиент сам создаёт аккаунт (логин, пароль, ФИО, e-mail, телефон,
  согласие на обработку ПДн). После регистрации сразу открывается личный кабинет клиента;
- **Демо-роли** — быстрый выбор роли без пароля (переключатель ролей в меню виден только в этой демо-сессии; у пользователя, вошедшего по логину/паролю или зарегистрированного, его нет).

**API** (AC-03, публичные эндпоинты, без токена):
- `POST /api/v1/auth/register` — регистрация (роль `client`, пароль хранится как
  PBKDF2-HMAC-SHA256 хэш с солью);
- `POST /api/v1/auth/login` — вход по логину/паролю, возвращает токен и профиль;
- `GET /api/v1/auth/me` — профиль текущего пользователя.

Таблица `users` в БД `customers` (миграция `0003_users`). Выход — кнопка «Выйти» внизу меню.

## 6.1. Production-авторизация

Для курсовой работы используется **демо-режим**: сервисы запускаются с `AUTH_DISABLED=true`
и проверяют роли по заголовкам `X-Debug-User` / `X-Debug-Roles`, которые фронтенд
подставляет при выборе роли.

В production-профиле подключается **Keycloak** (OIDC, Authorization Code + PKCE, проверка
JWT по JWKS): конфигурация realm — `deploy\keycloak\ias-pc-realm.json`
(пользователи `client1`, `client2`, `manager`, `supply`, `engineer`, `director`, `admin`;
пароль = логин).

> Примечание: на этой машине Keycloak 26 в dev-режиме не стартует (ошибка Quarkus
> re-augmentation), поэтому для локального стенда выбран демо-режим.

---

## 7. Docker Compose и Kubernetes

Готовые конфигурации лежат в `deploy/`:

- `deploy\compose\docker-compose.yml` + `init-db.sql` — PostgreSQL, RabbitMQ, Keycloak,
  8 сервисов, frontend, NGINX, Prometheus, Grafana, backup;
- `deploy\k8s\base\` — `kustomization.yaml`, `infra.yaml`, `services.yaml`,
  `gateway-frontend-monitoring.yaml` (Namespace, ConfigMap/Secret, StatefulSet PostgreSQL
  и RabbitMQ, 8 Deployment с репликами и пробами, Ingress, NetworkPolicy, CronJob бэкапа);
- `deploy\nginx\nginx.conf` — HTTPS-терминация, маршрутизация `/api/v1/*`, запрет `/internal/*`;
- `deploy\monitoring\prometheus.yml`, `deploy\scripts\backup.sh`, `restore.sh`.

Запуск Compose (после установки/перезагрузки Docker Desktop с WSL2):
```powershell
docker compose -f C:\Users\lebzy\OneDrive\Desktop\ias-pc\deploy\compose\docker-compose.yml up -d --build
```

Kubernetes:
```powershell
kubectl apply -k C:\Users\lebzy\OneDrive\Desktop\ias-pc\deploy\k8s\base
```

---

## 8. Структура репозитория

```
ias-pc/
├─ backend/
│  ├─ common/ias_common/      # общий рантайм: config, db, auth, events, outbox, messaging, relay, metrics, errors
│  ├─ services/<service>/     # 8 сервисов: models.py, schemas.py, api.py, main.py, asgi.py, graphql_api.py (analytics)
│  │  ├─ alembic.ini
│  │  └─ migrations/          # Alembic: initial_schema, 0002_outbox_inbox
│  ├─ tests/                  # test_acceptance.py (T-01..T-07), test_service_imports.py (40 тестов всего)
│  ├─ Dockerfile              # один образ на сервис: --build-arg SERVICE=<name>
│  └─ .venv/                  # виртуальное окружение Python 3.12
├─ frontend/                  # React + TS + Vite: страницы Login, Catalog, Warehouse, Requests,
│  │                          # Configurator, Orders, Assembly, Analytics, Audit; dist/ (собран)
│  ├─ .env                    # VITE_AUTH_DISABLED=true, VITE_API_BASE=http://127.0.0.1
│  └─ Dockerfile, nginx.conf
├─ deploy/                    # compose, k8s, nginx, keycloak, monitoring, scripts
├─ tools/
│  ├─ runtime/                # PostgreSQL, RabbitMQ, NGINX, JDK, Keycloak (локальные бинарники)
│  ├─ start-all.ps1           # запуск всего стенда
│  ├─ run_service.py          # запуск одного сервиса (uvicorn + SelectorEventLoop)
│  ├─ nginx-windows.conf      # конфиг шлюза :80 + SPA :8090
│  ├─ demo_scenario.py        # демо: жизнь заказа
│  └─ demo_services_check.py  # демо: сервисы/RBAC/события/GraphQL
└─ docs/                      # demo_services_result.txt, test_results_live.md/.json, текст отчёта
```

---

## 8.1. Доступ из любой точки мира (туннель)

Локальный стенд доступен только на `127.0.0.1`. Чтобы открыть его с другого
устройства (телефон/ноутбук), поднимите Cloudflare Quick Tunnel:

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-tunnel.ps1
```

Скрипт напечатает публичный HTTPS-адрес вида `https://<random>.trycloudflare.com` —
он один обслуживает SPA и API (в блоке :8090 NGINX проксирует `/api/v1/*`).
Адрес временный (меняется при перезапуске туннеля). Подробнее — `docs\remote_access.md`.

## 8.2. Восстановление доставки событий (если аналитика отстаёт)

Если сервис-потребитель или relay был перезапущен при недоступном RabbitMQ, у записей
`outbox_messages` может исчерпаться лимит попыток (`attempts = 10`, «Broker is not connected»).
Тогда события не публикуются и аналитика/сборка перестают обновляться. Восстановление:

```sql
-- в БД соответствующего сервиса (например, inventory / orders)
UPDATE outbox_messages SET attempts = 0, last_error = NULL
WHERE published_at IS NULL AND attempts >= 10;
```

После сброса перезапустить сервис-потребитель (assembly / analytics), чтобы он снова
подключился к RabbitMQ. Также в AC-07 исправлена обработка дублей `dim_product` (SCD2):
ETL выбирает последнюю запись и гасит лишние, поэтому события больше не «застревают».

## 8.3. Сброс данных (начать БД «сначала»)

```powershell
& C:\Users\lebzy\OneDrive\Desktop\ias-pc\backend\.venv\Scripts\python.exe C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\reset_data.py
```

Скрипт удаляет заявки, конфигурации, заказы, сделки, задания сборки, протоколы тестов,
поставки, резервы, движения склада, факты аналитики, журнал аудита и очереди
(outbox/inbox/consumer_offsets). Сохраняются: каталог (1021 комплектующее), правила
совместимости, пользователи, а также остатки `on_hand` (резервы сбрасываются в 0).
После сброса перезапустите сервисы (`tools\start-all.ps1` или перезапуск 8001–8008).

## 9. Известные ограничения

1. Keycloak 26 в dev-режиме на этой машине не стартует (Quarkus re-augmentation) —
   используется демо-авторизация; realm-конфигурация готова для Docker/K8s.
2. Docker Compose и Kubernetes-профили подготовлены, но не запускались: Docker Desktop
   установлен, WSL2 требует перезагрузки Windows (компонент `VirtualMachinePlatform`).
3. Графики и проверка T-08..T-10 (бэкап/восстановление, нагрузка 20 req/s, lag ETL)
   описаны в отчёте; живые прогоны на Compose/K8s не выполнялись.
4. При перезапуске стенда используйте `start-all.ps1` от администратора, чтобы корректно
   остановить старые процессы сервисов.
