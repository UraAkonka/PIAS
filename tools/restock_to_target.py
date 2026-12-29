"""Пополнение остатков склада: доводит остаток каждой позиции каталога до заданного уровня.

По умолчанию поднимает on_hand до 20 шт. для каждой позиции каталога (приходом через
POST /api/v1/supplies, роль supply/admin). Уже имеющиеся позиции не дублируются —
склад пополняется только на разницу.

Запуск (стенд поднят):
    C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\restock_to_target.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

API = "http://127.0.0.1:8090"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "restock_result.txt"
TARGET_ON_HAND = 20          # желаемый остаток по каждой позиции
H = {"X-Debug-User": "admin", "X-Debug-Roles": "admin"}


def main() -> int:
    log: list[str] = []

    def p(msg: str) -> None:
        log.append(msg)
        print(msg)

    c = httpx.Client(base_url=API, timeout=60)

    # все компоненты каталога (постранично)
    comps: list[dict] = []
    for off in range(0, 5000, 500):
        r = c.get(f"/api/v1/components?limit=500&offset={off}", headers=H)
        r.raise_for_status()
        page = r.json()
        if not page:
            break
        comps.extend(page)
    p(f"в каталоге: {len(comps)} позиций")

    # текущие остатки
    r = c.get("/api/v1/stock", headers=H)
    r.raise_for_status()
    stock = {s["part_id"]: s for s in r.json()}
    p(f"строк остатков: {len(stock)}")

    # сколько нужно долить
    need = []
    for x in comps:
        cur = stock.get(x["id"], {}).get("on_hand", 0)
        if cur < TARGET_ON_HAND:
            need.append({"part_id": x["id"], "qty": TARGET_ON_HAND - cur,
                         "unit_cost": int(x["price"] * 0.8)})
    p(f"требуют пополнения: {len(need)} позиций (цель {TARGET_ON_HAND} шт.)")

    # приход партиями по 100 строк
    supplied = 0
    for i in range(0, len(need), 100):
        chunk = need[i:i + 100]
        r = c.post("/api/v1/supplies", headers=H, json={
            "supplier_id": "demo-supplier",
            "supplier_name": "ООО Демо-Поставщик",
            "document_no": f"RESTOCK-{i // 100 + 1:03d}",
            "note": "пополнение остатков до целевого уровня",
            "items": chunk,
        })
        if r.status_code == 201:
            supplied += len(chunk)
        else:
            p(f"[FAIL] chunk {i}: {r.status_code} {r.text[:160]}")
    p(f"оприходовано строк: {supplied}")

    # проверка
    r = c.get("/api/v1/stock", headers=H)
    r.raise_for_status()
    stock2 = r.json()
    cat_ids = {x["id"] for x in comps}
    below = sum(1 for s in stock2 if s["part_id"] in cat_ids and s["on_hand"] < TARGET_ON_HAND)
    total_on_hand = sum(s["on_hand"] for s in stock2)
    p(f"строк остатков: {len(stock2)}, on_hand всего: {total_on_hand}, ниже цели (каталог): {below}")

    ok = supplied == len(need) and below == 0
    p("")
    p(f"ИТОГО: {'OK' if ok else 'FAIL'} — пополнено позиций: {supplied}, остаток >= {TARGET_ON_HAND} у всех")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(log), encoding="utf-8")
    print(f"\nОтчёт: {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
