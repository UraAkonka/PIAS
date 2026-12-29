# Результаты приёмочных испытаний (живой стенд)

- Дата: 17.12.2026 10:52 UTC
- Стенд: NGINX http://127.0.0.1, Keycloak http://127.0.0.1:8010/auth/token, PostgreSQL 127.0.0.1:5433, RabbitMQ 127.0.0.1:5672
- Продолжительность: 7.9 с

| ID | Проверка | Результат | Доказательство |
|---|---|---|---|
| T-07 | Авторизация/RBAC (Keycloak JWT) | PASS | no token -> 401: ok; client reads own requests -> 200: ok; engineer creates component -> 403: ok; client reads KPI -> 403: ok; manager reads audit -> 403: ok; director reads audit -> 200: ok; malformed token -> 401: ok |
| T-01 | Совместимость комплектующих | PASS | несовместимая (AM5 CPU + AM4 плата) -> 422 INCOMPATIBLE; совместимая -> 201 v1 total=7950000 |
| T-02 | Конкурентное резервирование (остаток 1) | FAIL | параллельные запросы -> [201, 201]; stock on_hand=1 reserved=0 |
| T-03 | Идемпотентность резервирования | PASS | reservation_id одинаков: True; reserved=3 |
| S-01 | Контрольный сценарий (заказ→резерв→сборка→тесты→выдача→сделка) | PASS | order ORD-20261217-956E571A: READY -> COMPLETED; deal amount=7950000 |
| T-05 | Неуспешный тест запрещает READY | PASS | order status after failed test = CONFIRMED |
| T-06 | Аналитическая загрузка и сверка | FAIL | orders_confirmed=2, revenue=7950000, сверка: difference=None ok=None |
| T-08 | Восстановление БД из резервной копии | FAIL | pg_dump exit=1, pg_restore exit=1, восстановлено заказов=, RTO(тест)=0.2 с |
