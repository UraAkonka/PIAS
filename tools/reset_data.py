"""Сброс транзакционных данных ИАС (начать БД «сначала»).

Удаляет заявки, конфигурации, заказы, сделки, задания сборки, протоколы тестов,
поставки, резервы, движения склада, факты аналитики, журнал аудита и очереди
(outbox/inbox/consumer_offsets). СОХРАНЯЕТ: каталог комплектующих и правила
совместимости, пользователей и клиентов, а также остатки `on_hand` (сбрасывает
только резервы `reserved = 0`).

Запуск:
  C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\reset_data.py
"""
from __future__ import annotations

import sys

import psycopg

BASE = "postgresql://ias_{db}:ias-pg@127.0.0.1:5433/{db}"

# Таблицы, которые чистим (в порядке, безопасном для FK)
TRUNCATE = {
    "customers": ["requests", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "configurator": ["configurations", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "orders": ["deals", "order_items", "orders", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "assembly": ["test_protocols", "assembly_jobs", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "inventory": ["reservation_items", "reservations", "supply_items", "supplies",
                  "stock_movements", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "analytics": ["fact_order_item", "fact_order", "fact_assembly", "fact_stock_snapshot",
                  "fact_request", "quarantine_events", "event_store", "etl_runs",
                  "dim_product", "dim_customer", "dim_date", "dim_status",
                  "outbox_messages", "inbox_messages", "consumer_offsets"],
    "audit": ["audit_records", "outbox_messages", "inbox_messages", "consumer_offsets"],
    "catalog": ["outbox_messages", "inbox_messages", "consumer_offsets"],
}


def main() -> int:
    for db, tables in TRUNCATE.items():
        dsn = BASE.format(db=db)
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                for t in tables:
                    cur.execute(f"DELETE FROM {t}")
                    if cur.rowcount:
                        print(f"{db}.{t}: удалено {cur.rowcount}")
                if db == "inventory":
                    cur.execute("UPDATE stock SET reserved = 0, version = 1, updated_at = NOW()")
                    print(f"inventory.stock: сброшены резервы (on_hand сохранён), строк {cur.rowcount}")
            conn.commit()

    # Итоговая сводка
    print("\n--- осталось ---")
    for db in ("customers", "configurator", "orders", "assembly", "inventory", "analytics", "audit", "catalog"):
        with psycopg.connect(BASE.format(db=db)) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
                tabs = [r[0] for r in cur.fetchall()]
                counts = {}
                for t in ("requests", "configurations", "orders", "deals", "assembly_jobs",
                          "test_protocols", "supplies", "reservations", "fact_order",
                          "audit_records", "components", "users", "stock"):
                    if t in tabs:
                        cur.execute(f"SELECT count(*) FROM {t}")
                        counts[t] = cur.fetchone()[0]
                print(db, counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
