"""Генератор ER-схемы БД (Mermaid) для курсовой работы.

Пишет docs/er_diagram.mmd (исходник Mermaid) и docs/er_diagram.html
(страница с рендером через mermaid из CDN — открывается в браузере,
оттуда можно сохранить PNG/SVG для вставки в отчёт).

Схема — 8 отдельных баз (по одному сервису на БД, ADR-003):
catalog, inventory, customers, configurator, orders, assembly, analytics, audit.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

# (таблица, [колонки])  — первичный ключ отмечен как PK, внешние ключи как FK
SCHEMA: dict[str, dict[str, list[str]]] = {
    "catalog": {
        "components": ["PK id", "sku", "name", "category", "brand", "specs", "price",
                       "price_version", "currency", "is_active", "description"],
        "price_history": ["PK id", "FK component_id", "version", "price", "currency",
                          "changed_at", "changed_by"],
        "compatibility_rules": ["PK id", "kind", "category_a", "category_b", "params",
                                "version", "is_active", "description"],
    },
    "inventory": {
        "stock": ["PK id", "part_id", "warehouse_id", "on_hand", "reserved", "version"],
        "supplies": ["PK id", "supplier_id", "supplier_name", "document_no", "received_at", "note"],
        "supply_items": ["PK id", "FK supply_id", "part_id", "qty", "unit_cost"],
        "reservations": ["PK id", "order_id", "status", "idempotency_key", "expires_at",
                         "correlation_id", "released_at", "written_off_at"],
        "reservation_items": ["PK id", "FK reservation_id", "part_id", "qty"],
        "stock_movements": ["PK id", "part_id", "warehouse_id", "kind", "qty", "ref_id",
                            "actor", "created_at"],
    },
    "customers": {
        "customers": ["PK id", "owner_subject", "full_name", "email", "phone",
                      "consent_reference", "is_active"],
        "requests": ["PK id", "FK customer_id", "budget", "purpose", "preferences",
                     "status", "comment", "created_by", "correlation_id"],
    },
    "configurator": {
        "configurations": ["PK id", "request_id", "version", "status", "items",
                           "total_price", "currency", "rules_version", "compatibility",
                           "notes", "created_by", "approved_by", "approved_at"],
    },
    "orders": {
        "orders": ["PK id", "number", "FK customer_id", "request_id", "configuration_id",
                   "configuration_version", "status", "price_snapshot", "currency",
                   "reservation_id", "idempotency_key", "version", "created_by",
                   "manager_id", "correlation_id", "confirmed_at", "required_at",
                   "cancelled_at", "completed_at", "cancel_reason", "last_error"],
        "order_items": ["PK id", "FK order_id", "part_id", "sku", "name", "category",
                        "qty", "price", "price_version", "cost"],
        "deals": ["PK id", "FK order_id", "amount", "currency", "completed_at"],
    },
    "assembly": {
        "assembly_jobs": ["PK id", "order_id", "order_number", "status", "items",
                          "engineer_id", "started_at", "testing_at", "completed_at",
                          "last_test_passed", "last_test_summary", "test_attempts",
                          "correlation_id"],
        "test_protocols": ["PK id", "FK job_id", "order_id", "passed", "tests", "summary",
                           "tested_by", "tested_at", "is_final"],
    },
    "analytics": {
        "dim_date": ["PK date_key", "full_date", "day", "month", "quarter", "year", "week_number"],
        "dim_product": ["PK id", "part_id", "sku", "name", "category", "manufacturer",
                        "valid_from", "valid_to", "is_current"],
        "dim_customer": ["PK id", "customer_ref_hash", "customer_segment"],
        "dim_status": ["PK status_code", "status_name"],
        "fact_order": ["PK id", "event_id", "order_id", "FK date_key", "FK customer_key",
                       "order_amount", "cost_amount", "item_count", "on_time_flag",
                       "confirmed_at", "promised_at", "issued_at", "status", "loaded_at",
                       "occurred_at", "reconciliation_error"],
        "fact_order_item": ["PK id", "event_id", "FK date_key", "FK product_key", "order_id",
                            "part_id", "sku", "category", "quantity", "revenue_amount",
                            "cost_amount"],
        "fact_assembly": ["PK id", "event_id", "FK date_key", "FK product_key", "order_id",
                          "job_id", "duration_minutes", "test_passed_flag", "started_at",
                          "completed_at", "loaded_at"],
        "fact_request": ["PK id", "event_id", "request_id", "FK date_key", "budget",
                         "purpose", "created_at"],
        "fact_stock_snapshot": ["PK id", "event_id", "part_id", "FK date_key", "on_hand",
                                "reserved", "available", "version", "cause", "occurred_at"],
        "etl_runs": ["PK id", "started_at", "finished_at", "events_received", "events_loaded",
                     "events_duplicated", "events_quarantined", "reconciliation_errors",
                     "max_lag_seconds", "status"],
        "quarantine_events": ["PK id", "event_id", "event_type", "error_code",
                              "error_message", "payload", "received_at", "resolved"],
        "event_store": ["PK id", "event_id", "event_type", "aggregate_id", "version",
                        "occurred_at", "schema_version", "producer", "correlation_id",
                        "payload", "applied_at"],
    },
    "audit": {
        "audit_records": ["PK id", "event_id", "occurred_at", "actor_id", "actor_roles",
                          "service", "action", "resource_type", "resource_id", "outcome",
                          "correlation_id", "details", "received_at", "seq"],
    },
}


def mermaid() -> str:
    lines: list[str] = ["erDiagram"]
    for db, tables in SCHEMA.items():
        lines.append(f"    %% === база данных {db} ===")
        for t, cols in tables.items():
            lines.append(f"    {t} {{")
            for c in cols:
                parts = c.split(" ", 1)
                mark = parts[0] if parts[0] in ("PK", "FK") else None
                name = parts[1] if mark else c
                # Mermaid erDiagram требует тип: <type> <name> [PK|FK]
                ctype = "int" if any(k in name for k in ("_at", "_key", "price", "amount", "qty", "version",
                                                         "count", "total", "budget", "seq", "telephone")) else "string"
                if mark:
                    lines.append(f"        {ctype} {name} {mark}")
                else:
                    lines.append(f"        {ctype} {name}")
            lines.append("    }")
        # связи внутри БД (если есть FK)
        rel = {
            "catalog": [("components", "price_history", "1 : 0..*")],
            "inventory": [("supplies", "supply_items", "1 : 0..*"),
                           ("reservations", "reservation_items", "1 : 0..*")],
            "customers": [("customers", "requests", "1 : 0..*")],
            "orders": [("orders", "order_items", "1 : 0..*"),
                        ("orders", "deals", "1 : 0..1")],
            "assembly": [("assembly_jobs", "test_protocols", "1 : 0..*")],
            "analytics": [("dim_date", "fact_order", "1 : 0..*"),
                           ("dim_date", "fact_order_item", "1 : 0..*"),
                           ("dim_date", "fact_assembly", "1 : 0..*"),
                           ("dim_date", "fact_request", "1 : 0..*"),
                           ("dim_date", "fact_stock_snapshot", "1 : 0..*"),
                           ("dim_product", "fact_order_item", "1 : 0..*"),
                           ("dim_product", "fact_assembly", "1 : 0..*"),
                           ("dim_customer", "fact_order", "1 : 0..*")],
        }.get(db, [])
        for left, right, label in rel:
            lines.append(f'    {left} ||--o{{ {right} : "{label}"')
    return "\n".join(lines)


HTML = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>ER-схема БД ИАС ПК</title>
<style>
  body {{ margin: 0; padding: 24px; font-family: "Segoe UI", Arial, sans-serif; background: #fff; }}
  h1 {{ font-size: 20px; }}
  .hint {{ color: #666; font-size: 13px; margin-bottom: 16px; }}
  #diagram {{ overflow: auto; }}
</style>
</head>
<body>
<h1>ER-схема базы данных — ИАС сборки ПК под заказ</h1>
<div class="hint">8 логических баз (по одной на микросервис). Правая кнопка на схеме → «Сохранить изображение» (PNG).</div>
<pre class="mermaid">
{diagram}
</pre>
<script type="module">
  import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs";
  mermaid.initialize({{ startOnLoad: true, theme: "default" }});
</script>
</body>
</html>
"""


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    mmd = mermaid()
    (DOCS / "er_diagram.mmd").write_text(mmd, encoding="utf-8")
    (DOCS / "er_diagram.html").write_text(HTML.format(diagram=mmd), encoding="utf-8")
    tables = sum(len(t) for t in SCHEMA.values())
    print(f"ER-схема: {len(SCHEMA)} баз, {tables} таблиц")
    print("  docs/er_diagram.mmd")
    print("  docs/er_diagram.html  (открыть в браузере, сохранить PNG)")


if __name__ == "__main__":
    main()
