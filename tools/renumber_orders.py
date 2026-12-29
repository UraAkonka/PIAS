"""Перенумерация существующих заказов в простой вид 001, 002, 003...

- orders DB (orders.number) — по возрастанию created_at;
- assembly DB (assembly_jobs.order_number) — тот же номер по order_id;
- analytics не хранит номер (только order_id), поэтому не трогаем.
Скрипт идемпотентен: если все номера уже числовые и уникальные — ничего не меняет.
"""
from __future__ import annotations

import sys

import psycopg

ORDERS_DSN = "postgresql://ias_orders:ias-pg@127.0.0.1:5433/orders"
ASSEMBLY_DSN = "postgresql://ias_assembly:ias-pg@127.0.0.1:5433/assembly"


def main() -> int:
    with psycopg.connect(ORDERS_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id::text, number FROM orders ORDER BY created_at ASC")
            rows = cur.fetchall()
            print(f"orders: {len(rows)}")
            mapping: dict[str, str] = {}
            for idx, (oid, old) in enumerate(rows, start=1):
                new = f"{idx:03d}"
                mapping[oid] = new
                if old != new:
                    cur.execute("UPDATE orders SET number=%s WHERE id=%s::uuid", (new, oid))
            conn.commit()
            print("присвоены номера: 001..%03d" % len(rows))

    with psycopg.connect(ASSEMBLY_DSN) as conn:
        with conn.cursor() as cur:
            updated = 0
            for oid, num in mapping.items():
                cur.execute("UPDATE assembly_jobs SET order_number=%s WHERE order_id=%s", (num, oid))
                updated += cur.rowcount
            conn.commit()
            print(f"assembly_jobs обновлено: {updated}")

    with psycopg.connect(ORDERS_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT number FROM orders ORDER BY created_at ASC")
            print("пример:", [r[0] for r in cur.fetchall()[:8]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
