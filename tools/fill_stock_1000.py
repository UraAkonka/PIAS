"""Заполнение склада: 1000 позиций номенклатуры (каталог + остатки на складе).

Создаёт 1000 комплектующих через AC-01 (каталог) и приходует их через AC-02
(поставка POST /api/v1/supplies), чтобы на складе появились остатки on_hand.
Уже существующие SKU пропускаются (идемпотентно по SKU).

Запуск (стенд поднят, демо-режим):
    C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\fill_stock_1000.py
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import httpx

API = "http://127.0.0.1"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "fill_stock_result.txt"
TOTAL = 1000

H = {"X-Debug-User": "admin", "X-Debug-Roles": "admin"}

# Шаблоны категорий: (категория, бренды, генератор specs, диапазон цены в копейках)
BRANDS = {
    "cpu": ["AMD", "Intel", "AMD", "Intel"],
    "motherboard": ["ASUS", "Gigabyte", "MSI", "ASRock"],
    "memory": ["Crucial", "Kingston", "G.Skill", "Corsair"],
    "gpu": ["Palit", "MSI", "Gigabyte", "ASUS"],
    "psu": ["DeepCool", "Corsair", "be quiet!", "Seasonic"],
    "case": ["DeepCool", "Zalman", "NZXT", "Lian Li"],
    "storage": ["Samsung", "Kingston", "WD", "Crucial"],
    "cooler": ["ID-COOLING", "Thermalright", "Noctua", "DeepCool"],
}
PRICE = {
    "cpu": (600000, 4500000), "motherboard": (500000, 3000000),
    "memory": (300000, 2500000), "gpu": (2000000, 9000000),
    "psu": (300000, 1500000), "case": (250000, 1200000),
    "storage": (300000, 2000000), "cooler": (150000, 900000),
}


def make_specs(category: str, i: int) -> dict:
    if category == "cpu":
        sock = random.choice(["AM4", "AM5", "LGA1700"])
        return {"socket": sock, "cores": random.choice([4, 6, 8, 12, 16]),
                "threads": random.choice([8, 12, 16, 24]), "tdp": random.choice([65, 95, 125]),
                "base_ghz": round(random.uniform(2.8, 4.2), 1)}
    if category == "motherboard":
        sock = random.choice(["AM4", "AM5", "LGA1700"])
        ram = "DDR5" if sock == "AM5" else random.choice(["DDR4", "DDR5"])
        return {"socket": sock, "ram_slots": random.choice([2, 4]),
                "ram_types": [ram], "form_factor": random.choice(["ATX", "mATX", "Mini-ITX"]),
                "memory_form_factors": ["DIMM"]}
    if category == "memory":
        return {"ram_type": random.choice(["DDR4", "DDR5"]), "capacity_gb": random.choice([8, 16, 32, 64]),
                "speed_mhz": random.choice([3200, 3600, 4800, 5600]), "form_factor": "DIMM"}
    if category == "gpu":
        return {"vram_gb": random.choice([4, 6, 8, 12, 16]), "tdp": random.choice([75, 115, 165, 250]),
                "length_mm": random.choice([200, 240, 280, 330])}
    if category == "psu":
        return {"watt": random.choice([450, 550, 650, 750, 850]),
                "efficiency": random.choice(["80+ Bronze", "80+ Gold", "80+ Platinum"])}
    if category == "case":
        return {"form_factors": ["ATX", "mATX", "Mini-ITX"], "gpu_max_length_mm": random.choice([260, 300, 340, 380]),
                "cooler_max_height_mm": random.choice([150, 160, 170])}
    if category == "storage":
        return {"type": random.choice(["NVMe", "SATA SSD"]), "interface": random.choice(["PCIe 3.0", "PCIe 4.0", "SATA"]),
                "capacity_gb": random.choice([256, 512, 1024, 2048, 4096])}
    if category == "cooler":
        return {"sockets": ["AM4", "AM5", "LGA1700"], "tdp_max": random.choice([120, 150, 250]),
                "height_mm": random.choice([120, 150, 160])}
    return {}


def main() -> int:
    log: list[str] = []

    def p(msg: str) -> None:
        log.append(msg)
        print(msg)

    c = httpx.Client(base_url=API, timeout=30)

    # существующие SKU — пропускаем
    r = c.get("/api/v1/components?limit=500", headers=H)
    r.raise_for_status()
    existing = {x["sku"] for x in r.json()}
    p(f"уже в каталоге: {len(existing)} SKU")

    cats = list(BRANDS)
    per = TOTAL // len(cats)          # 125 на категорию
    made = 0
    t0 = time.time()
    for ci, cat in enumerate(cats):
        for k in range(per):
            idx = ci * per + k + 1
            sku = f"{cat[:3].upper()}-{idx:04d}"
            if sku in existing:
                continue
            lo, hi = PRICE[cat]
            payload = {
                "sku": sku,
                "name": f"{BRANDS[cat][k % len(BRANDS[cat])]} {cat} #{idx}",
                "category": cat,
                "brand": BRANDS[cat][k % len(BRANDS[cat])],
                "price": random.randint(lo, hi),
                "specs": make_specs(cat, idx),
                "description": f"Позиция номенклатуры {sku} (демо-склад)",
            }
            r = c.post("/api/v1/components", headers=H, json=payload)
            if r.status_code == 201:
                made += 1
            elif r.status_code == 409:
                continue
            else:
                p(f"[FAIL] {sku}: {r.status_code} {r.text[:120]}")
        if (ci + 1) % 2 == 0:
            p(f"  создано комплектующих: {made}")

    p(f"создано новых комплектующих: {made} за {time.time() - t0:.1f} с")

    # теперь все компоненты (первые 1000 постранично)
    all_comps: list[dict] = []
    for off in range(0, TOTAL, 500):
        r = c.get(f"/api/v1/components?limit=500&offset={off}", headers=H)
        r.raise_for_status()
        all_comps.extend(r.json())
    p(f"в каталоге всего: {len(all_comps)}")

    # приходуем на склад: одна поставка, по 1-3 шт. каждой позиции
    items = [{"part_id": x["id"], "qty": random.randint(1, 3), "unit_cost": int(x["price"] * 0.8)}
             for x in all_comps]
    # отправляем партиями по 100 строк, чтобы не превысить лимиты запроса
    supplied = 0
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        r = c.post("/api/v1/supplies", headers=H, json={
            "supplier_id": "demo-supplier",
            "supplier_name": "ООО Демо-Поставщик",
            "document_no": f"DOC-{i // 100 + 1:03d}",
            "note": "заполнение склада: 1000 позиций",
            "items": chunk,
        })
        if r.status_code == 201:
            supplied += len(chunk)
        else:
            p(f"[FAIL] supply chunk {i}: {r.status_code} {r.text[:160]}")
    p(f"оприходовано строк поставки: {supplied}")

    # проверка остатков
    r = c.get("/api/v1/stock", headers=H)
    r.raise_for_status()
    stock = r.json()
    total_on_hand = sum(s["on_hand"] for s in stock)
    total_reserved = sum(s["reserved"] for s in stock)
    p(f"строк остатков: {len(stock)}, on_hand всего: {total_on_hand}, reserved: {total_reserved}")

    ok = len(all_comps) >= TOTAL and len(stock) >= TOTAL
    p("")
    p(f"ИТОГО: {'OK' if ok else 'FAIL'} — каталог {len(all_comps)} позиций, склад {len(stock)} строк")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(log), encoding="utf-8")
    print(f"\nОтчёт: {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
