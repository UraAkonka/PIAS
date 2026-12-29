#!/usr/bin/env python
"""
seed.py — наполнение ИАС компании по сборке ПК тестовыми данными через API.

Данные идут через HTTP-шлюз (NGINX :80), поэтому создаются события
RequestCreated / StockChanged, их видят ETL в AC-07 и журнал аудита AC-09.
Скрипт идемпотентен: повторный запуск не ломает данные.

Запуск:
    backend\\.venv\\Scripts\\python.exe tools\\seed.py
    backend\\.venv\\Scripts\\python.exe tools\\seed.py --requests 30 --supply-mult 20

Требует поднятого стенда (tools\\start-all.ps1).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1"

# Демо-режим авторизации: роль admin даёт доступ ко всем операциям.
HDR = {
    "X-Debug-User": "admin",
    "X-Debug-Roles": "admin",
    "Content-Type": "application/json",
}

# ---------------------------------------------------------------------------
# Новые комплектующие (SKU, название, категория, характеристики, цена)
# Характеристики в том же формате, что уже используется в демо-данных.
# ---------------------------------------------------------------------------
NEW_COMPONENTS = [
    # Процессоры
    ("CPU-7700X",  "AMD Ryzen 7 7700X",     "cpu",
     "tdp=105; cores=8; socket=AM5; threads=16; base_ghz=4.5", 32000),
    ("CPU-9600X",  "AMD Ryzen 5 9600X",     "cpu",
     "tdp=65; cores=6; socket=AM5; threads=12; base_ghz=3.9", 24000),
    ("CPU-14600K", "Intel Core i5-14600K",  "cpu",
     "tdp=125; cores=14; socket=LGA1700; threads=20; base_ghz=3.5", 28000),
    ("CPU-14700K", "Intel Core i7-14700K",  "cpu",
     "tdp=125; cores=20; socket=LGA1700; threads=28; base_ghz=3.4", 42000),
    # Материнские платы
    ("MB-A620M",   "ASUS Prime A620M-K",    "motherboard",
     "socket=AM5; ram_slots=4; ram_types=DDR5; form_factor=mATX", 12000),
    ("MB-X670E",   "ASUS ROG Strix X670E",  "motherboard",
     "socket=AM5; ram_slots=4; ram_types=DDR5; form_factor=ATX", 35000),
    ("MB-B760M",   "MSI B760M Mortar",      "motherboard",
     "socket=LGA1700; ram_slots=4; ram_types=DDR4; form_factor=mATX", 15000),
    ("MB-Z790",    "Gigabyte Z790 AORUS",   "motherboard",
     "socket=LGA1700; ram_slots=4; ram_types=DDR5; form_factor=ATX", 28000),
    # Память
    ("RAM-32-DDR5",  "Corsair 32GB DDR5-5600",  "memory",
     "ram_type=DDR5; speed_mhz=5600; capacity_gb=32; form_factor=DIMM", 12500),
    ("RAM-64-DDR5",  "Kingston 64GB DDR5-6000", "memory",
     "ram_type=DDR5; speed_mhz=6000; capacity_gb=64; form_factor=DIMM", 26000),
    # Видеокарты
    ("GPU-4070",     "GeForce RTX 4070 12GB",   "gpu",
     "tdp=200; vram_gb=12; length_mm=280", 62000),
    ("GPU-4070TI",   "GeForce RTX 4070 Ti 16GB", "gpu",
     "tdp=285; vram_gb=16; length_mm=305", 92000),
    ("GPU-7800XT",   "Radeon RX 7800 XT 16GB",  "gpu",
     "tdp=263; vram_gb=16; length_mm=280", 68000),
    # Накопители
    ("STORAGE-NVME1T", "Samsung 980 1TB NVMe", "storage",
     "capacity_gb=1000; interface=NVMe; form_factor=M.2", 7500),
    ("STORAGE-NVME2T", "WD Black SN850X 2TB",  "storage",
     "capacity_gb=2000; interface=NVMe; form_factor=M.2", 16000),
    ("STORAGE-SSD1T",  "Kingston A400 1TB SSD","storage",
     "capacity_gb=1000; interface=SATA; form_factor=2.5", 6000),
    # Блоки питания
    ("PSU-750W",   "Corsair RM750 750W",   "psu",
     "power_w=750; efficiency=gold", 9500),
    ("PSU-850W",   "be quiet! 850W Gold",  "psu",
     "power_w=850; efficiency=gold", 12500),
    ("PSU-1000W",  "Seasonic Prime 1000W", "psu",
     "power_w=1000; efficiency=titanium", 18000),
    # Корпуса
    ("CASE-ITX",   "Cooler Master NR200 ITX", "case",
     "form_factors=mini-ITX; gpu_max_length_mm=330; cooler_max_height_mm=155", 8500),
    ("CASE-TOWER-BIG", "NZXT H7 Flow Full Tower", "case",
     "form_factors=ATX/mATX/ITX; gpu_max_length_mm=400; cooler_max_height_mm=180", 11000),
    # Охлаждение
    ("COOL-AIO-240", "DeepCool LT520 240 AIO", "cooler",
     "sockets=AM4/AM5/LGA1700; tdp_max=220; height_mm=65", 11000),
    ("COOL-AIO-360", "Arctic Liquid Freezer 360", "cooler",
     "sockets=AM4/AM5/LGA1700; tdp_max=300; height_mm=65", 15000),
]

# ---------------------------------------------------------------------------
# Поставки на склад (SKU, закупочная цена). Объём считается как 5 * mult.
# ---------------------------------------------------------------------------
SUPPLY_SKUS = [
    ("CPU-5600", 10000),   ("CPU-7600", 16000),
    ("CPU-7700X", 27000),  ("CPU-9600X", 20000),
    ("CPU-12400F", 9500),  ("CPU-14600K", 24000),
    ("CPU-14700K", 36000),
    ("MB-B650M", 12000),   ("MB-B660M", 9000),
    ("MB-A620M", 10000),   ("MB-X670E", 30000),
    ("MB-B760M", 12500),   ("MB-Z790", 24000),
    ("RAM-16-DDR5", 5500), ("RAM-32-DDR5", 10500),
    ("RAM-64-DDR5", 22000),
    ("RAM-16-DDR4", 3500), ("RAM-32-DDR4", 7000),
    ("GPU-4060", 30000),   ("GPU-4060TI", 45000),
    ("GPU-4070", 53000),   ("GPU-4070TI", 80000),
    ("GPU-7800XT", 58000), ("GPU-IGPU", 0),
    ("STORAGE-NVME1T", 6500), ("STORAGE-NVME2T", 14000),
    ("STORAGE-SSD1T", 5000),
    ("PSU-750W", 8000),    ("PSU-850W", 10500),
    ("PSU-1000W", 15500),
    ("CASE-TOWER", 4500),  ("CASE-MINI", 3800),
    ("CASE-ITX", 7000),    ("CASE-TOWER-BIG", 9500),
    ("COOL-STOCK", 2000),  ("COOL-TOWER", 4800),
    ("COOL-AIO-240", 9000), ("COOL-AIO-360", 12000),
]

# ---------------------------------------------------------------------------
# Пул заявок клиентов: (бюджет, назначение, комментарий)
# ---------------------------------------------------------------------------
REQUEST_POOL = [
    (45000,  "Домашний офисный ПК",        "тихий, без RGB"),
    (60000,  "Учебный ПК для студента",    ""),
    (75000,  "Игровой ПК 1080p",           "киберспорт, 144 Гц"),
    (80000,  "Офисный ПК для бухгалтерии", "1С, Excel"),
    (95000,  "ПК для дизайнера",           "Photoshop / Figma"),
    (110000, "Игровой ПК 1440p",           "RTX 4060 Ti"),
    (120000, "ПК для стриминга",           "OBS, 2 монитора"),
    (150000, "Игровой ПК 4K",              "RTX 4070 Ti"),
    (180000, "Рабочая станция для монтажа","Premiere, DaVinci"),
    (200000, "Рабочая станция для 3D",     "Blender, Unreal"),
    (55000,  "ПК для удалённой работы",    "Zoom, Teams"),
    (90000,  "Домашний мультимедиа ПК",    "4K-видео"),
    (130000, "Игровой ПК для VR",          "SteamVR"),
    (70000,  "ПК для школьника",           "онлайн-уроки"),
    (160000, "ПК для программиста",        "Docker, IDE"),
    (100000, "Игровой ПК для киберспорта", "CS2, Valorant"),
    (115000, "ПК для звукозаписи",         "USB-интерфейс"),
    (140000, "ПК для 3D-моделирования",    "AutoCAD"),
    (85000,  "ПК для бухгалтерии",         "с запасом"),
    (190000, "Флагманский игровой ПК",     "всё по максимуму"),
]

# ---------------------------------------------------------------------------
# HTTP-обёртка
# ---------------------------------------------------------------------------
def http(method: str, path: str, body=None, timeout: float = 10.0):
    """Возвращает (status, payload). status=0 — сетевая ошибка."""
    url = BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(url, data=data, method=method, headers=HDR)
    try:
        with urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else None)
    except HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw
    except URLError as e:
        return 0, str(e.reason)
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def is_ok(status: int) -> bool:
    return 200 <= status < 300


def ensure_service(name: str, health_path: str = "/healthz") -> bool:
    s, _ = http("GET", health_path, timeout=3)
    mark = "OK" if is_ok(s) else f"FAIL ({s})"
    print(f"  [{name:<12}] {health_path} -> {mark}")
    return is_ok(s)


# ---------------------------------------------------------------------------
# Шаги наполнения
# ---------------------------------------------------------------------------
def check_services() -> bool:
    print("== Проверка сервисов ==")
    checks = [
        ("catalog", 8001), ("inventory", 8002), ("customers", 8003),
        ("configurator", 8004), ("orders", 8005), ("assembly", 8006),
        ("analytics", 8007), ("audit", 8008),
    ]
    all_ok = True
    for name, port in checks:
        if not ensure_service(name, f":{port}/healthz"):
            all_ok = False
    return all_ok


def seed_catalog() -> None:
    print("\n== Каталог: добавление комплектующих ==")
    created = existed = failed = 0
    for sku, name, category, chars, price in NEW_COMPONENTS:
        body = {
            "sku": sku,
            "name": name,
            "category": category,
            "characteristics": chars,
            "price": price,
        }
        s, resp = http("POST", "/api/v1/catalog/components", body)
        if is_ok(s):
            created += 1
            print(f"  + {sku:<16} {name}")
        elif s in (400, 409):
            existed += 1
        else:
            failed += 1
            print(f"  ! {sku}: HTTP {s} {resp}")
    print(f"  итог: создано {created}, уже было {existed}, ошибок {failed}")


def seed_stock(mult: int) -> None:
    print(f"\n== Склад: поставки (множитель {mult}) ==")
    created = failed = 0
    for sku, price in SUPPLY_SKUS:
        qty = max(5, 5 * mult)
        body = {
            "supplier_id": "sup-seed",
            "supplier_name": "ООО Комплект",
            "document": f"SEED-{sku}",
            "sku": sku,
            "quantity": qty,
            "purchase_price": price,
        }
        s, resp = http("POST", "/api/v1/inventory/supplies", body)
        if is_ok(s):
            created += 1
            print(f"  + {sku:<16} +{qty}")
        else:
            failed += 1
            print(f"  ! {sku}: HTTP {s} {resp}")
    print(f"  итог: поставок {created}, ошибок {failed}")


def seed_requests(n: int) -> None:
    print(f"\n== Заявки клиентов ({n} шт.) ==")
    created = failed = 0
    pool = list(REQUEST_POOL)
    random.shuffle(pool)
    for i in range(n):
        budget, purpose, comment = pool[i % len(pool)]
        # небольшой разброс бюджета, чтобы KPI выглядели «живыми»
        budget = int(budget * random.uniform(0.92, 1.08) // 500 * 500)
        body = {
            "budget": budget,
            "purpose": purpose,
            "comment": comment,
        }
        s, resp = http("POST", "/api/v1/customers/requests", body)
        if is_ok(s):
            created += 1
            print(f"  + budget={budget:<7} purpose={purpose}")
        else:
            failed += 1
            print(f"  ! HTTP {s} {resp}")
    print(f"  итог: заявок {created}, ошибок {failed}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="Наполнение ИАС тестовыми данными")
    ap.add_argument("--requests", type=int, default=20,
                    help="сколько заявок создать (по умолчанию 20)")
    ap.add_argument("--supply-mult", type=int, default=10,
                    help="множитель объёма поставок (по умолчанию 10 -> 50 шт/SKU)")
    ap.add_argument("--skip-catalog", action="store_true")
    ap.add_argument("--skip-stock", action="store_true")
    ap.add_argument("--skip-requests", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    print("ИАС seed.py — наполнение через API http://127.0.0.1")
    if not check_services():
        print("\n! Часть сервисов недоступна. Запусти start-all.ps1 и повтори.")
        return 1

    if not args.skip_catalog:
        seed_catalog()
    if not args.skip_stock:
        seed_stock(args.supply_mult)
    if not args.skip_requests:
        seed_requests(args.requests)

    print(f"\nГотово за {time.time() - t0:.1f} с.")
    print("Обнови страницу http://127.0.0.1:8090 — данные появятся в UI.")
    print("Дальше: запусти tools\\demo_scenario.py, чтобы создать заказы.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
