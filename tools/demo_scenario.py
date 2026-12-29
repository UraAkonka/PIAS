"""Демонстрационный сценарий «жизнь заказа» для защиты курсовой.

Проходит весь путь: каталог -> заявка -> конфигурация -> согласование ->
заказ (событие OrderConfirmed) -> задание сборки (событие из RabbitMQ) ->
сборка и тесты -> выдача -> сделка -> KPI аналитики -> аудит.

Запуск (стенд должен быть поднят):
    C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\demo_scenario.py

В демо-режиме (AUTH_DISABLED=true) авторизация передаётся заголовками
X-Debug-User / X-Debug-Roles — ровно так же, как это делает фронтенд.
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path

import httpx

API = "http://127.0.0.1"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo_scenario_result.txt"

LOG: list[str] = []


def step(name: str, ok: bool, detail: str = "") -> None:
    line = f"[{'OK' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else "")
    LOG.append(line)
    print(line)


def H(user: str, role: str) -> dict[str, str]:
    return {"X-Debug-User": user, "X-Debug-Roles": role}


def main() -> int:
    c = httpx.Client(base_url=API, timeout=30)

    # 0. Проверка стенда
    ok = True
    for port in range(8001, 8009):
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/readyz", timeout=5)
            ready = r.status_code == 200
        except Exception:
            ready = False
        ok = ok and ready
        step(f"сервис :{port} готов", ready)
    if not ok:
        print("\nСтенд не готов. Поднимите его: tools\\start-all.ps1 (от администратора)")
        return 2

    # 1. Каталог
    r = c.get("/api/v1/components?limit=100", headers=H("manager", "manager"))
    r.raise_for_status()
    comps = {x["sku"]: x for x in r.json()}
    # Совместимый набор: AM4 CPU + AM4 плата + DDR4 + видеокарта + БП + корпус + SSD + кулер
    want = ["CPU-5600", "MB-B550M", "RAM-16-DDR4", "GPU-4060", "PSU-550",
            "CASE-TOWER", "SSD-512", "COOL-STOCK"]
    picked = [comps[s] for s in want if s in comps]
    step("каталог: выбраны комплектующие", len(picked) >= 6,
         ", ".join(p["sku"] for p in picked))

    # 2. Клиент: заявка
    r = c.post("/api/v1/requests", headers=H("client1", "client"), json={
        "budget": 12_000_000, "purpose": "демо-сборка на защите", "comment": "e2e demo",
    })
    step("клиент создал заявку", r.status_code == 201, r.text[:120])
    if r.status_code != 201:
        return 1
    req_id = r.json()["id"]

    # 3. Менеджер: конфигурация по этой заявке
    items = [{"part_id": p["id"], "qty": 1} for p in picked]
    r = c.post("/api/v1/configurations/check", headers=H("manager", "manager"),
               json={"items": items})
    step("проверка совместимости", r.status_code < 500, r.text[:120])
    r = c.post("/api/v1/configurations", headers=H("manager", "manager"),
               json={"request_id": req_id, "items": items, "notes": "demo"})
    step("менеджер собрал конфигурацию", r.status_code == 201, r.text[:120])
    if r.status_code != 201:
        return 1
    cfg = r.json()
    cfg_id = cfg.get("configuration_id") or cfg.get("id")
    version = cfg.get("version", 1)
    step("конфигурация: версия и итог", True,
         f"version={version}, total={cfg.get('total_amount')} {cfg.get('currency', '')}")

    # 4. Согласование
    r = c.post(f"/api/v1/configurations/{cfg_id}/approve", headers=H("manager", "manager"))
    step("менеджер согласовал", r.status_code == 200, r.text[:120])

    # 5. Заказ
    key = "demo-" + uuid.uuid4().hex[:8]
    r = c.post("/api/v1/orders", headers={**H("manager", "manager"), "Idempotency-Key": key},
               json={"request_id": req_id, "configuration_id": cfg_id,
                     "configuration_version": version})
    step("менеджер создал заказ (OrderConfirmed)", r.status_code in (201, 202), r.text[:120])
    if r.status_code not in (201, 202):
        return 1
    order = r.json()
    order_id = order.get("order_id") or order.get("id")

    # 6. Задание сборки появляется из события OrderConfirmed (асинхронно, RabbitMQ)
    job = None
    for _ in range(20):
        r = c.get("/api/v1/jobs", headers=H("engineer", "engineer"))
        if r.status_code == 200:
            jobs = [j for j in r.json() if j.get("order_id") == order_id]
            if jobs:
                job = jobs[0]
                break
        time.sleep(1)
    step("RabbitMQ: создано задание сборки по заказу", job is not None,
         f"job={job.get('job_id') if job else 'нет'}")
    if not job:
        return 1
    job_id = job.get("job_id") or job.get("id")

    # 7. Инженер: старт и успешные тесты
    r = c.post(f"/api/v1/jobs/{job_id}/start", headers=H("engineer", "engineer"))
    step("инженер начал сборку (AssemblyStarted)", r.status_code == 200, r.text[:100])
    r = c.post(f"/api/v1/jobs/{job_id}/tests", headers=H("engineer", "engineer"),
               json={"passed": True, "final": True, "summary": "demo: все тесты пройдены",
                     "tests": [{"name": "POST", "passed": True, "details": "ok"},
                               {"name": "stress", "passed": True, "details": "ok"}]})
    step("тесты пройдены (AssemblyCompleted)", r.status_code in (200, 201), r.text[:120])

    # 8. Заказ готов к выдаче
    status = None
    for _ in range(15):
        r = c.get(f"/api/v1/orders/{order_id}", headers=H("manager", "manager"))
        status = (r.json() or {}).get("status")
        if status == "READY":
            break
        time.sleep(1)
    step("заказ перешёл в READY", status == "READY", f"status={status}")

    # 9. Выдача: списание со склада и сделка
    r = c.post(f"/api/v1/orders/{order_id}/complete", headers=H("manager", "manager"))
    step("выдача заказа (списание, OrderCompleted)", r.status_code in (200, 202), r.text[:120])
    r = c.get(f"/api/v1/orders/{order_id}/deal", headers=H("manager", "manager"))
    deal = r.json() if r.status_code == 200 else {}
    step("сделка создана", r.status_code == 200, f"amount={deal.get('amount')} {deal.get('currency')}")

    # 10. Аналитика: KPI и GraphQL
    r = c.get("/api/v1/reports/kpi", headers=H("manager", "manager"))
    kpi = r.json() if r.status_code == 200 else {}
    step("KPI-отчёт (REST)", r.status_code == 200,
         json.dumps(kpi.get("kpi", {}), ensure_ascii=False)[:160])
    r = c.post("/api/v1/graphql", headers=H("manager", "manager"),
               json={"query": "{ kpi { conversionPercent averageOrderValue grossMarginPercent } }"})
    gql = r.json() if r.status_code == 200 else {}
    step("KPI-отчёт (GraphQL)", r.status_code == 200 and "data" in gql,
         json.dumps(gql.get("data", gql), ensure_ascii=False)[:160])

    # 11. Аудит
    r = c.get("/api/v1/audit?limit=5", headers=H("director", "management"))
    step("аудит: чтение журнала", r.status_code == 200, r.text[:120])

    # Итог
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
