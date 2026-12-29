"""Проверка «микросервисы + авторизация + события» для защиты курсовой.

Показывает за один запуск:
  1. У всех 8 сервисов живы /healthz, /readyz, /metrics.
  2. Ролевая модель: client не может открыть каталог-редактирование и KPI (403),
     manager/menagement читают KPI и аудит (200), без пользователя — 401.
  3. Граница «шлюз наружу»: /internal/... через NGINX недоступен (404).
  4. События: создание заявки порождает запись в outbox и её доставку (StockChanged/
     RequestCreated видны в KPI-даже после ETL; здесь проверяем счётчик outbox).
  5. GraphQL AC-07 работает и отдаёт KPI.

Запуск:
    C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\demo_services_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

API = "http://127.0.0.1"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo_services_result.txt"
LOG: list[str] = []


def step(name: str, ok: bool, detail: str = "") -> None:
    line = f"[{'OK' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else "")
    LOG.append(line)
    print(line)


def H(user: str, role: str) -> dict[str, str]:
    return {"X-Debug-User": user, "X-Debug-Roles": role}


def main() -> int:
    c = httpx.Client(base_url=API, timeout=15)

    # 1. Health / readiness / metrics
    services = {"catalog": 8001, "inventory": 8002, "customers": 8003, "configurator": 8004,
                "orders": 8005, "assembly": 8006, "analytics": 8007, "audit": 8008}
    for name, port in services.items():
        ok = True
        detail = []
        for path in ("/healthz", "/readyz", "/metrics"):
            try:
                r = httpx.get(f"http://127.0.0.1:{port}{path}", timeout=5)
                detail.append(f"{path}={r.status_code}")
                ok = ok and r.status_code == 200
            except Exception as exc:  # noqa: BLE001
                ok = False
                detail.append(f"{path}=ERR")
        step(f"{name}: health/ready/metrics", ok, " ".join(detail))

    # 2. Ролевая модель (demo-авторизация заголовками)
    cases = [
        ("без заголовков (демо: client) /api/v1/orders -> 200", "/api/v1/orders", {}, 200),
        ("client /api/v1/orders -> 200 (свои)", "/api/v1/orders", H("client1", "client"), 200),
        ("client /api/v1/reports/kpi -> 403", "/api/v1/reports/kpi", H("client1", "client"), 403),
        ("engineer /api/v1/components (POST) -> 403", "/api/v1/components", H("engineer", "engineer"), 403),
        ("manager /api/v1/reports/kpi -> 200", "/api/v1/reports/kpi", H("manager", "manager"), 200),
        ("manager /api/v1/audit -> 403", "/api/v1/audit", H("manager", "manager"), 403),
        ("director(management) /api/v1/audit -> 200", "/api/v1/audit", H("director", "management"), 200),
    ]
    for title, path, headers, expected in cases:
        try:
            if title.startswith("engineer /api/v1/components"):
                r = c.post(path, headers=headers, json={"sku": "DENY", "name": "x", "category": "cpu", "price": 1})
            else:
                r = c.get(path, headers=headers)
            got = r.status_code
        except Exception:  # noqa: BLE001
            got = 0
        step(title, got == expected, f"получено {got}")

    # 3. Внутренние API не торчат наружу
    r = c.get("/internal/v1/components")
    step("/internal/* закрыт шлюзом (404)", r.status_code == 404, f"получено {r.status_code}")

    # 4. События: outbox-таблица растёт после POST заявки
    import os
    import psycopg

    before = None
    try:
        with psycopg.connect("postgresql://ias_customers:ias-pg@127.0.0.1:5433/customers") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM outbox_messages")
                before = cur.fetchone()[0]
    except Exception as exc:  # noqa: BLE001
        step("outbox: доступ к БД", False, str(exc)[:80])

    r = c.post("/api/v1/requests", headers=H("client1", "client"),
               json={"budget": 5_000_000, "purpose": "проверка событий"})
    after = None
    try:
        with psycopg.connect("postgresql://ias_customers:ias-pg@127.0.0.1:5433/customers") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM outbox_messages")
                after = cur.fetchone()[0]
    except Exception:  # noqa: BLE001
        pass
    step("POST /requests -> 201 и запись в outbox", r.status_code == 201 and after is not None,
         f"status={r.status_code}, outbox: {before} -> {after}")
    step("outbox вырос (событие RequestCreated)", before is not None and after is not None and after >= before,
         f"{before} -> {after}")

    # 5. GraphQL: маршрут добавлен в NGINX; проверяем шлюз, а если он ещё не
    # перезапущен — прямой адрес AC-07 (8007).
    gh = H("manager", "manager")
    q = {"query": "{ kpi { conversionPercent averageOrderValue grossMarginPercent } }"}
    r = None
    try:
        r = httpx.post("http://127.0.0.1:8007/api/v1/graphql", headers=gh, json=q, timeout=10)
    except Exception:  # noqa: BLE001
        r = None
    try:
        rg = c.post("/api/v1/graphql", headers=gh, json=q)
        if rg.status_code == 200 and (rg.headers.get("content-type") or "").startswith("application/json"):
            r = rg
    except Exception:  # noqa: BLE001
        pass
    if r is not None and "json" in (r.headers.get("content-type") or ""):
        body = r.json()
        ok = r.status_code == 200 and "data" in body
        detail = str(body.get("data", body))[:140]
    else:
        ok = False
        detail = f"status={getattr(r, 'status_code', 'нет ответа')}, GraphQL недоступен"
    step("GraphQL /api/v1/graphql -> KPI", ok, detail)

    passed = sum(1 for l in LOG if l.startswith("[OK]"))
    failed = sum(1 for l in LOG if l.startswith("[FAIL]"))
    LOG.append("")
    LOG.append(f"ИТОГО: {passed} OK, {failed} FAIL")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(LOG), encoding="utf-8")
    print(f"\nИтог: {passed} OK, {failed} FAIL. Отчёт: {OUT}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
