# ИАС компании по сборке ПК под заказ — документация

Информационно-аналитическая система (ИАС) компании, которая собирает персональные
компьютеры под заказ. Документ описывает **как система устроена и как работает**:
архитектуру, сервисы, данные, события, роли, пользовательские сценарии, API,
аналитику, тесты и запуск.

---

## 1. Назначение системы

ИАС автоматизирует полный цикл заказа ПК:

1. клиент оставляет заявку с бюджетом (и, при желании, сразу собирает конфигурацию);
2. система проверяет совместимость комплектующих по правилам каталога;
3. из согласованной конфигурации создаётся заказ с резервом деталей на складе;
4. заказ поступает в сборку: инженер видит задание, состав, начинает сборку, фиксирует тесты;
5. после успешных тестов заказ готов к выдаче — списание резерва, сделка;
6. руководство видит KPI/аналитику (GraphQL), все действия пишутся в журнал аудита.

Система построена как **микросервисная** (8 сервисов FastAPI), с отдельной БД у каждого
сервиса, асинхронным обменом событиями через RabbitMQ (шаблон outbox/inbox + DLQ),
RBAC-ролями и веб-интерфейсом на React+TypeScript.

---

## 2. Архитектура

### 2.1. Компоненты

| Компонент | Назначение | Порт (локально) |
|---|---|---|
| **catalog** (AC-01) | каталог комплектующих, правила совместимости, история цен | 8001 |
| **inventory** (AC-02) | склад: остатки, поставки, резервы, движения | 8002 |
| **customers** (AC-03) | клиенты, заявки, регистрация/вход | 8003 |
| **configurator** (AC-04) | проверка и хранение конфигураций (версии спецификаций) | 8004 |
| **orders** (AC-05) | заказы, сделки, резерв/списание/отмена | 8005 |
| **assembly** (AC-06) | задания сборки, тесты, протоколы | 8006 |
| **analytics** (AC-07) | ETL событий, факты/измерения, отчёты, KPI, GraphQL | 8007 |
| **audit** (AC-09) | журнал аудита (сбор событий аудита) | 8008 |
| **PostgreSQL** | 8 отдельных баз: `catalog`, `inventory`, `customers`, `configurator`, `orders`, `assembly`, `analytics`, `audit`; пользователи `ias_<svc>` | 5433 |
| **RabbitMQ** | шина событий (exchange `ias.events`, DLX `ias.dlx`) | 5672 |
| **NGINX** | шлюз: `/api/v1/*` → сервисы, SPA на :8090, `/internal/*` закрыт | 80, 8090 |
| **frontend** | SPA React 18 + TypeScript + Vite | отдаётся NGINX :8090 |
| **Cloudflare Tunnel** | публичный HTTPS-доступ к :8090 | внешний |

Схема взаимодействия:

```
Браузер → NGINX (:8090 / :80) → /api/v1/* → микросервисы (8001–8008) → PostgreSQL
                                      ↓
                              RabbitMQ (ias.events)
                                      ↓
   analytics / assembly / orders / audit (консьюмеры, идемпотентно через inbox)
```

### 2.2. Синхронные и асинхронные связи

- **Синхронно (REST, InternalClient)**: configurator → catalog (компоненты и правила);
  orders → configurator/customers/inventory (конфигурация, заявка, резерв/списание);
  assembly → orders (события); analytics читает данные через события.
- **Асинхронно (события)**: всё, что должно переживать недоступность сервисов —
  через **outbox**: бизнес-изменение и запись события пишутся в одной транзакции БД
  (`outbox_messages`), фоновый relay публикует событие в RabbitMQ и помечает
  `published_at`. Потребитель применяет событие **идемпотентно** через `inbox_messages`
  (уникальный `event_id`), повторная доставка не создаёт дублей.

### 2.3. События

Конверт события: `event_id, type, aggregate_id, version, occurred_at, schema_version,
producer, correlation_id, payload`.

| Событие | Кто публикует | Кто потребляет | Смысл |
|---|---|---|---|
| `RequestCreated` | customers | analytics | создана заявка |
| `StockChanged` | inventory | analytics | изменился остаток (поставка/резерв/списание) |
| `OrderConfirmed` | orders | assembly, analytics | заказ подтверждён, резерв создан |
| `AssemblyStarted` | assembly | analytics | сборка начата |
| `AssemblyCompleted` | assembly | orders, analytics | тесты завершены (успех/неуспех) |
| `OrderCompleted` | orders | assembly, analytics | заказ выдан, сделка |
| `OrderCancelled` | orders | assembly | заказ отменён → задание удаляется |
| `AuditEvent` | все сервисы | audit | запись журнала аудита |
| `OrderCompensationRequested` | orders | orders (компенсация) | откат резерва при сбое |

Очереди (`QUEUE_CONSUMERS`): `analytics.events`, `assembly.jobs`, `orders.assembly`,
`audit.events`, `orders.compensation`. При ошибке обработки сообщение уходит в DLQ
(`ias.dlx`), аналитика ведёт `quarantine_events`.

### 2.4. Базы данных (ER-схема)

Подробная ER-схема: [er_diagram.png](er_diagram.png) / [er_diagram.svg](er_diagram.svg) /
[er_diagram.html](er_diagram.html) / [er_diagram.mmd](er_diagram.mmd).

Основные таблицы по сервисам:

- **catalog**: `components` (sku, name, category, brand, price, specs JSON, currency, version),
  `compatibility_rules` (kind, category_a/b, params JSON, version, is_active), `price_history`.
- **inventory**: `stock` (part_id, on_hand, reserved, available = on_hand − reserved),
  `supplies`/`supply_items`, `reservations`/`reservation_items`, `stock_movements`.
- **customers**: `customers` (owner_subject, ФИО, email, phone), `requests`
  (budget, purpose, preferences, status NEW/ORDERED/CANCELLED, created_by), `users`
  (username, password_hash, role, is_active).
- **configurator**: `configurations` (request_id, version, status DRAFT/APPROVED/ORDERED,
  items JSON, total_price, rules_version, compatibility JSON, created_by).
- **orders**: `orders` (number, customer_id, request_id, configuration_id/version, status,
  price_snapshot JSON, reservation_id, created_by, manager_id, idempotency_key),
  `order_items`, `deals`.
- **assembly**: `assembly_jobs` (order_id, order_number, status PENDING/IN_PROGRESS/DONE/FAILED,
  items JSON, engineer_id, started_at, completed_at, test_attempts), `test_protocols`.
- **analytics**: `fact_request`, `fact_stock_snapshot`, `fact_order`, `fact_order_item`,
  `fact_assembly`, `dim_product` (SCD2: is_current/valid_from/valid_to), `dim_customer`,
  `dim_date`, `dim_status`, `etl_runs`, `event_store`, `quarantine_events`.
- **audit**: `audit_records` (actor, action, resource_type/id, outcome, correlation_id, details).
- во всех БД: `outbox_messages`, `inbox_messages`, `consumer_offsets`, `alembic_version`.

### 2.5. Авторизация и роли

Два режима:

- **Демо-режим (локально/защита)**: `AUTH_DISABLED=true`. Пользователь входит через
  `/api/v1/auth/login` (логин/пароль, PBKDF2-HMAC-SHA256), фронт шлёт Bearer-токен;
  если токена нет, но пришёл `X-Debug-User` — сервис берёт субъекта и роли из
  `X-Debug-User`/`X-Debug-Roles`. Демо-пользователи создаются при старте
  (`SEED_DEMO_DATA=true`): `client1`, `manager`, `supply`, `engineer`, `director`,
  `admin` (пароль = логин).
- **Production**: `AUTH_DISABLED=false`, Keycloak OIDC (Authorization Code + PKCE),
  JWT проверяется локально (issuer/audience/подпись/expiry, JWKS-кэш), роли из
  `realm_access.roles`. В этом режиме `X-Debug-*` не используются.

Роли (RBAC): `client, manager, supply, engineer, management, admin, service`.
Проверки — на каждом эндпоинте (`principal.require(...)`), отказы пишутся в аудит
(`access.denied`).

### 2.6. NGINX

`tools\nginx-windows.conf`: слушает :80 и :8090. Маршруты `/api/v1/*` проксируются
на сервисы, `/realms/` и `/resources/` — на Keycloak, `/internal/*` → 404 (внутренние
API не доступны извне), `/` на :8090 отдаёт SPA (`frontend/dist`), на :80 — health-text.

### 2.7. Надёжность

- **Идемпотентность**: `Idempotency-Key` для создания резервов/заказов; повторный
  запрос возвращает тот же результат.
- **Outbox/inbox**: события не теряются при недоступности брокера; повторная доставка
  безопасна. Relay повторяет публикацию до `outbox_max_attempts` (10).
- **Резервирование**: конкурентные резервы одной позиции сериализуются
  (`SELECT … FOR UPDATE`); при нехватке — `409`.
- **Отмена/компенсация**: отмена заказа освобождает резерв и удаляет задание сборки.
- **DLQ/карантин**: события, не прошедшие валидацию ETL, попадают в `quarantine_events`.
- **Восстановление**: если relay исчерпал попытки (брокер был недоступен), в БД сервиса
  выполняется `UPDATE outbox_messages SET attempts = 0, last_error = NULL WHERE published_at IS NULL AND attempts >= 10;`
  и перезапускается потребитель.

---

## 3. Пользовательские сценарии (как это работает)

### 3.1. Клиент

1. Регистрируется/входит (`/login`), создаёт заявку на странице «Заявки»
   (бюджет, назначение, комментарий).
2. Либо собирает ПК сам в «Конфигураторе ПК»: выбирает комплектующие по категориям
   (CPU, материнская плата, память, видеокарта, БП, корпус, кулер, накопитель).
   - Списки фильтруются: поиск, «в наличии», «только совместимые с выбранными».
   - «Проверить совместимость» → `POST /api/v1/configurations/check`.
   - Кнопка **«Оформить заказ»** (у клиента нет отдельной «Сохранить конфигурацию»):
     конфигурация сохраняется, автоматически утверждается и оформляется заказ;
     заявка переходит в `ORDERED`.
3. Видит свои заказы и их номера (`001`, `002`, …) в «Заказах и сделках» и в «Заявках».

### 3.2. Менеджер / администратор

- Видит все заявки и заказы, может согласовывать конфигурации и оформлять заказы:
  «Сохранить конфигурацию» → `DRAFT` → «Согласовать» → «Оформить заказ».
- Выдаёт заказ (статус `READY` → «Выдать»): списание резерва, сделка, `COMPLETED`.
- Отменяет заказ (резерв освобождается, задание сборки удаляется).

### 3.3. Инженер-сборщик

1. Видит заявки в статусе `NEW` (только сумма, без конфигурации) на странице «Заявки»
   и может нажать «Сконфигурировать» — собрать ПК; после сохранения заказ оформляется
   **от имени клиента-владельца заявки** (`created_by` = клиент, `manager_id` = инженер).
2. На странице «Сборка и тесты» видит задания: заказ (номер), статус, инженер, даты,
   число попыток тестов, фильтр по статусу.
3. Открывает задание: состав сборки (таблица комплектующих), статусы, протоколы.
   - `PENDING` → кнопка **«Начать сборку»** → `IN_PROGRESS` (пишется `started_at`);
   - форма фиксации тестов (POST, MemTest86, стресс-тест, SMART) → протокол;
     при успехе `DONE`, при неуспехе `FAILED` (заказ не получает «готов»).

### 3.4. Снабжение / склад

- Страница «Склад и поставки»: остатки (`on_hand`, `reserved`, `available`),
  поставки (`POST /api/v1/supplies`), поиск и пагинация.

### 3.5. Руководство / аналитика

- Страница «Аналитика и KPI»: GraphQL-запросы к `POST /api/v1/graphql` — KPI
  (конверсия, средний чек, валовая маржа, оборачиваемость, время сборки, доля успешных
  тестов, выполнение в срок, дефицит), продажи, остатки, спрос, сборка.
- Отчёты и ETL-статус (`/api/v1/reports/*`, `/api/v1/etl/status`), журнал аудита.

### 3.6. Статусы (жизненный цикл)

**Заявка**: `NEW` → `ORDERED` (после оформления заказа) | `CANCELLED`.
**Конфигурация**: `DRAFT` → `APPROVED` → `ORDERED`.
**Заказ**: `RESERVING` → `CONFIRMED` → (`READY`) → `COMPLETING` → `COMPLETED` |
`CANCELLED`.
**Задание сборки**: `PENDING` → `IN_PROGRESS` → `DONE` | `FAILED` (при отмене заказа
удаляется).

---

## 4. API (кратко)

Все API под `/api/v1/*` через NGINX; внутренние — `/internal/v1/*` (закрыты извне).

| Сервис | Основные эндпоинты |
|---|---|
| catalog | `GET/POST /components`, `PATCH /components/{id}`, `POST /components/{id}/price`, `GET/POST /compatibility-rules`, `DELETE /compatibility-rules/{id}` |
| inventory | `GET /stock`, `GET /stock/{part_id}`, `GET/POST /supplies`, `POST /reservations`, `GET /reservations/{id}`; internal: `POST /reservations/{id}/release`, `POST /reservations/{id}/complete` |
| customers | `POST/GET /requests`, `GET /requests/{id}`, `PATCH /requests/{id}/status`, `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `GET/POST /customers` |
| configurator | `POST /configurations/check`, `POST/GET /configurations`, `GET /configurations/{id}`, `POST /configurations/{id}/approve`, `POST /configurations/{id}/mark-ordered` |
| orders | `POST/GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/complete`, `POST /orders/{id}/cancel`, `GET /deals`; internal: `POST /internal/v1/orders/from-configuration` |
| assembly | `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/start`, `POST/GET /jobs/{id}/tests` |
| analytics | `GET /reports/{kpi,sales,stock,demand,assembly,audit-summary}`, `GET /etl/status`, `POST /etl/reconcile`, `POST /etl/replay`, `POST /graphql` |
| audit | `GET /audit`, `GET /audit/{id}`, `GET /audit/summary/by-action` |

---

## 5. Аналитика и GraphQL

- ETL-конвейер (AC-07): консьюмер получает события, применяет идемпотентно
  (`event_store`), наполняет факты и измерения; прогоны фиксируются в `etl_runs`.
- `dim_product` — SCD Type 2 (версии названия/категории), дубли гасятся.
- GraphQL-схема: `kpi`, `sales`, `stock`, `demand`, `assembly`; роли — `management`,
  `admin`, `manager`. Ролевые срезы: `supply` → только остатки, `engineer` → только
  сборка, клиент → отказ 403.

---

## 6. Тесты

`backend\tests`: 40 тестов (pytest). Приёмочные сценарии T-01…T-07:
- T-01 совместимость (несовместимый сокет → 422; неизвестное правило → ручная проверка);
- T-02 конкурентный резерв последней единицы (один 201, другой 409);
- T-03 идемпотентность (повторный ключ → тот же результат/заказ);
- T-04 доставка событий, идемпотентное задание сборки, контракт outbox-конверта;
- T-05 сборка/тесты: неуспешный тест запрещает «готов», повторная выдача списывает один раз;
- T-06 аналитика: replay не дублирует факт, реконсиляция, карантин невалидного события;
- T-07 авторизация: клиент не читает чужой заказ, запрещённая операция → отказ.

Результаты: [test_results_live.md](test_results_live.md), [pytest_output.txt](pytest_output.txt).

---

## 6.1. Показатели (KPI) и правила расчёта

| KPI | Правило расчёта | Источник |
|---|---|---|
| KPI-01 Конверсия заявок в заказы, % | 100 × заявки с подтверждённым заказом / все заявки когорты | AC-03, AC-05 |
| KPI-02 Средний чек, руб. | сумма завершённых продаж / число сделок | AC-05 |
| KPI-03 Валовая маржа, % | 100 × (выручка − себестоимость проданных деталей) / выручка | AC-05 |
| KPI-04 Оборачиваемость запасов | себестоимость продаж / полусумма стоимости запасов на границы периода | AC-02, AC-05 |
| KPI-05 Среднее время сборки, мин | среднее (completed_at − started_at) по завершённым заданиям | AC-06 |
| KPI-06 Доля успешных тестов, % | 100 × успешные сборки / сборки с завершённым итоговым испытанием | AC-06 |
| KPI-07 Выдача в срок, % | 100 × выданные в срок / все выданные с известным сроком | AC-05 |
| KPI-08 Дефицит, % | 100 × строки с requested_qty > available_qty / проверенные строки | AC-02 |

При нулевом знаменателе выводится «Нет данных»; при неполной себестоимости общая маржа
блокируется.

## 6.2. Функциональные и нефункциональные требования

**Функциональные:** FR-01 каталог/поставки/цены, FR-02 проверка состава ПК, FR-03 заявки
и заказы, FR-04 резервирование одной транзакцией, FR-05 задания и тесты (неуспешный тест
запрещает готовность), FR-06 выдача/сделка/списание (одна сделка на заказ, повтор не
меняет списание), FR-07 KPI и отчёты, FR-08 разграничение доступа и аудит.

**Нефункциональные:** NFR-01 p95 чтения ≤ 500 мс и резерва ≤ 2 с при 20 req/s и 50
пользователях; NFR-02 RPO ≤ 24 ч, RTO ≤ 4 ч; NFR-03 отставание витрины ≤ 15 мин,
отчёт за месяц ≤ 5 с; NFR-04 шифрование трафика, разделение прав, аудит; NFR-05
независимый выпуск сервисов и совместимость контрактов.

## 6.3. Безопасность и моделирование угроз

Модель STRIDE: подмена субъекта — проверка токена и получателя; изменение данных —
серверный расчёт цен, ограничения БД, контроль версии; отказ от действия — регистрация
исполнителя, времени и результата, поиск по `correlation_id`; утечка — ролевой доступ
к отказам; отказ в обслуживании — тайм-ауты, DLQ, лимиты; повышение привилегий — RBAC
на каждом эндпоинте и проверка принадлежности объекта.

## 6.4. Проектирование по TOGAF ADM

Preliminary (принципы API-first, владение данными, безопасность по умолчанию) → A
(видение, цели, стейкхолдеры) → B (IDEF0, карта бизнеса) → C (ER-модель, потоки данных)
→ D (технологии: Docker Compose + Kubernetes, сеть, БД, брокер, мониторинг) → E/F
(MVP, интеграция, план перехода) → G/H (ADR, тесты, контроль изменений).

## 7. Запуск и эксплуатация

### 7.1. Локальный запуск (Windows, без Docker)

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-all.ps1
```

Скрипт поднимает PostgreSQL 5433, RabbitMQ 5672, 8 сервисов (8001–8008), NGINX (80/8090).
Открыть: **http://127.0.0.1:8090**.

Отдельный сервис: `backend\.venv\Scripts\python.exe tools\run_service.py <name> <port>`.

### 7.2. Публичный доступ

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\lebzy\OneDrive\Desktop\ias-pc\tools\start-tunnel.ps1
```

Cloudflare Quick Tunnel (`--protocol http2`), адрес вида
`https://<random>.trycloudflare.com` меняется при перезапуске; текущий адрес —
в [remote_access.md](remote_access.md) и `tools\logs\cloudflared.log`.

### 7.3. Служебные скрипты

| Скрипт | Назначение |
|---|---|
| `tools\reset_data.py` | сброс транзакционных данных (заявки, заказы, сборки, тесты, факты, аудит); сохраняет каталог, пользователей, остатки `on_hand` |
| `tools\renumber_orders.py` | перенумерация заказов в `001, 002…` и синхронизация с заданиями сборки |
| `tools\fix_specs_by_name.py` | согласование характеристик с реальными названиями моделей |
| `tools\fill_stock_1000.py`, `tools\restock_to_target.py` | наполнение каталога и остатков |
| `tools\rename_components_real.py` | переименование комплектующих в реальные названия |
| `tools\demo_scenario.py`, `tools\demo_services_check.py` | демонстрация/проверка работы |
| `tools\gen_er_diagram.py` | генерация ER-схемы |

### 7.4. Docker Compose и Kubernetes

В `deploy\compose\docker-compose.yml` — сервисы и профили (postgres, rabbitmq, keycloak,
мониторинг). В `deploy\k8s\base` — манифесты (infra, services, gateway-frontend-monitoring,
kustomization). Для локального стенда используется демо-авторизация, в production-профиле —
Keycloak OIDC.

---
