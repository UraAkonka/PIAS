"""Переименование сгенерированных комплектующих в реальные названия товаров.

Заменяет placeholder-названия вида «DeepCool case #626» на адекватные названия
реальных моделей (процессоры, материнские платы, память, видеокарты, БП, корпуса,
накопители, кулеры), подобранные по категории и бренду. SKU не меняется.

Запуск (стенд поднят, роль admin/supply):
    C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\rename_components_real.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx

API = "http://127.0.0.1:8090"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "rename_result.txt"
H = {"X-Debug-User": "admin", "X-Debug-Roles": "admin"}

# Реальные модельные ряды по категориям и брендам (название товара + уточнение).
# Для каждой позиции подбирается ближайшее по смыслу название с номером модели.
NAMES: dict[str, dict[str, list[str]]] = {
    "cpu": {
        "AMD": [
            "AMD Ryzen 5 5600", "AMD Ryzen 5 5600G", "AMD Ryzen 5 5500", "AMD Ryzen 5 5700X",
            "AMD Ryzen 7 5700X", "AMD Ryzen 7 5800X", "AMD Ryzen 7 5800X3D", "AMD Ryzen 7 5700G",
            "AMD Ryzen 9 5900X", "AMD Ryzen 9 5950X", "AMD Ryzen 5 7600", "AMD Ryzen 5 7600X",
            "AMD Ryzen 7 7700", "AMD Ryzen 7 7700X", "AMD Ryzen 7 7800X3D", "AMD Ryzen 9 7900X",
            "AMD Ryzen 9 7950X", "AMD Ryzen 5 8600G", "AMD Ryzen 7 8700G", "AMD Ryzen 5 7500F",
            "AMD Ryzen 9 7900", "AMD Ryzen 7 9800X3D", "AMD Ryzen 5 9600X", "AMD Ryzen 7 9700X",
        ],
        "Intel": [
            "Intel Core i3-12100F", "Intel Core i5-12400F", "Intel Core i5-12400", "Intel Core i5-12600K",
            "Intel Core i5-13400F", "Intel Core i5-13600K", "Intel Core i7-12700K", "Intel Core i7-13700K",
            "Intel Core i9-13900K", "Intel Core i3-13100F", "Intel Core i5-14600KF", "Intel Core i7-14700K",
            "Intel Core i9-14900K", "Intel Core i5-14400F", "Intel Core i7-12700F", "Intel Core i9-12900K",
            "Intel Core i3-14100F", "Intel Core i5-13490F", "Intel Core i7-13790F", "Intel Core i5-12600KF",
        ],
    },
    "motherboard": {
        "ASUS": [
            "ASUS PRIME B550M-K", "ASUS TUF Gaming B550M-PLUS", "ASUS ROG STRIX B550-F GAMING",
            "ASUS PRIME B650M-A", "ASUS TUF Gaming B650M-PLUS", "ASUS ROG STRIX B650-A GAMING",
            "ASUS PRIME H610M-K D4", "ASUS TUF Gaming B660M-PLUS D4", "ASUS PRIME Z690-P D4",
            "ASUS ROG STRIX Z690-A GAMING", "ASUS PRIME B760M-K D4", "ASUS TUF Gaming B760M-PLUS",
            "ASUS PRIME H770-PLUS", "ASUS ROG STRIX X670E-A GAMING", "ASUS PRIME A620M-K",
            "ASUS TUF Gaming A620M-PLUS", "ASUS ROG STRIX B650E-F GAMING", "ASUS PRIME X670-P",
        ],
        "Gigabyte": [
            "Gigabyte B550M DS3H", "Gigabyte B550 AORUS Elite V2", "Gigabyte B650M DS3H",
            "Gigabyte B650 AORUS Elite AX", "Gigabyte H610M S2H", "Gigabyte B660M DS3H",
            "Gigabyte Z690 UD", "Gigabyte B760M DS3H", "Gigabyte B760 AORUS Elite AX",
            "Gigabyte X670 AORUS Elite AX", "Gigabyte A620M S2H", "Gigabyte Z790 UD",
            "Gigabyte B650M AORUS Elite AX", "Gigabyte H610M H", "Gigabyte B550M K",
        ],
        "MSI": [
            "MSI B550M PRO-VDH", "MSI MAG B550 TOMAHAWK", "MSI MPG B550 GAMING PLUS",
            "MSI PRO B650M-A WIFI", "MSI MAG B650 TOMAHAWK WIFI", "MSI MPG B650 EDGE WIFI",
            "MSI PRO H610M-E", "MSI PRO B660M-A DDR4", "MSI MAG B660 TOMAHAWK",
            "MSI PRO Z690-A", "MSI PRO B760M-P", "MSI MAG B760 TOMAHAWK WIFI",
            "MSI PRO X670-P WIFI", "MSI PRO A620M-E", "MSI MPG Z790 EDGE WIFI",
        ],
        "ASRock": [
            "ASRock B550M Pro4", "ASRock B550 Phantom Gaming 4", "ASRock B650M-HDV/M.2",
            "ASRock B650 Pro RS", "ASRock H610M-HDV/M.2", "ASRock B660M-HDV",
            "ASRock B760M-HDV/M.2", "ASRock B760 Pro RS", "ASRock X670E Steel Legend",
            "ASRock A620M-HDV/M.2", "ASRock Z790 Pro RS", "ASRock B550M-ITX/ac",
        ],
    },
    "memory": {
        "Crucial": [
            "Crucial CT8G4DFRA32A 8 ГБ DDR4-3200", "Crucial CT16G4DFRA32A 16 ГБ DDR4-3200",
            "Crucial CT32G4DFD832A 32 ГБ DDR4-3200", "Crucial CT16G48C40U5 16 ГБ DDR5-4800",
            "Crucial CT32G48C40U5 32 ГБ DDR5-4800", "Crucial CP2K16G56C46U5 32 ГБ DDR5-5600",
            "Crucial CT8G4SFRA32A 8 ГБ DDR4-3200 SO-DIMM", "Crucial CT16G4SFD832A 16 ГБ DDR4-3200 SO-DIMM",
            "Crucial CT32G56C46U5 32 ГБ DDR5-5600", "Crucial CT64G56C46U5 64 ГБ DDR5-5600",
        ],
        "Kingston": [
            "Kingston FURY Beast 8 ГБ DDR4-3200", "Kingston FURY Beast 16 ГБ DDR4-3200",
            "Kingston FURY Beast 32 ГБ DDR4-3200", "Kingston FURY Beast 16 ГБ DDR5-5600",
            "Kingston FURY Beast 32 ГБ DDR5-5600", "Kingston FURY Beast RGB 16 ГБ DDR4-3600",
            "Kingston FURY Beast RGB 32 ГБ DDR4-3600", "Kingston FURY Renegade 16 ГБ DDR4-3600",
            "Kingston FURY Renegade 32 ГБ DDR4-3600", "Kingston ValueRAM 8 ГБ DDR4-3200",
            "Kingston FURY Impact 16 ГБ DDR4-3200 SO-DIMM", "Kingston FURY Impact 32 ГБ DDR5-5600 SO-DIMM",
        ],
        "G.Skill": [
            "G.Skill Ripjaws V 8 ГБ DDR4-3200", "G.Skill Ripjaws V 16 ГБ DDR4-3200",
            "G.Skill Ripjaws V 32 ГБ DDR4-3200", "G.Skill Ripjaws V 16 ГБ DDR4-3600",
            "G.Skill Trident Z RGB 16 ГБ DDR4-3200", "G.Skill Trident Z RGB 32 ГБ DDR4-3600",
            "G.Skill Trident Z5 RGB 32 ГБ DDR5-5600", "G.Skill Trident Z5 RGB 64 ГБ DDR5-5600",
            "G.Skill Flare X5 16 ГБ DDR5-6000", "G.Skill Flare X5 32 ГБ DDR5-6000",
            "G.Skill Aegis 16 ГБ DDR4-3200", "G.Skill Aegis 32 ГБ DDR4-3200",
        ],
        "Corsair": [
            "Corsair Vengeance LPX 8 ГБ DDR4-3200", "Corsair Vengeance LPX 16 ГБ DDR4-3200",
            "Corsair Vengeance LPX 32 ГБ DDR4-3200", "Corsair Vengeance LPX 16 ГБ DDR4-3600",
            "Corsair Vengeance RGB PRO 16 ГБ DDR4-3200", "Corsair Vengeance RGB PRO 32 ГБ DDR4-3600",
            "Corsair Vengeance DDR5 16 ГБ DDR5-5600", "Corsair Vengeance DDR5 32 ГБ DDR5-5600",
            "Corsair Dominator Platinum RGB 32 ГБ DDR4-3200", "Corsair Dominator Titanium 32 ГБ DDR5-6000",
            "Corsair Vengeance 64 ГБ DDR5-6000", "Corsair Vengeance 8 ГБ DDR4-3200",
        ],
    },
    "gpu": {
        "Palit": [
            "Palit GeForce GTX 1650", "Palit GeForce RTX 3050 8 ГБ", "Palit GeForce RTX 3060 12 ГБ",
            "Palit GeForce RTX 3060 Ti", "Palit GeForce RTX 4060 8 ГБ", "Palit GeForce RTX 4060 Ti 8 ГБ",
            "Palit GeForce RTX 4070 12 ГБ", "Palit GeForce RTX 4070 Super", "Palit GeForce RTX 4070 Ti Super",
            "Palit GeForce RTX 4080 Super", "Palit GeForce RTX 4090", "Palit GeForce RTX 5060 Ti 16 ГБ",
            "Palit GeForce RTX 5070 12 ГБ", "Palit GeForce RTX 5080",
        ],
        "MSI": [
            "MSI GeForce GTX 1650 D6 Ventus", "MSI GeForce RTX 3050 Ventus 2X", "MSI GeForce RTX 3060 Ventus 2X 12 ГБ",
            "MSI GeForce RTX 3060 Ti Ventus 2X", "MSI GeForce RTX 4060 Ventus 2X Black", "MSI GeForce RTX 4060 Ti Ventus 2X",
            "MSI GeForce RTX 4070 Ventus 3X", "MSI GeForce RTX 4070 Super Ventus 3X", "MSI GeForce RTX 4070 Ti Super Ventus 3X",
            "MSI GeForce RTX 4080 Super Ventus 3X", "MSI GeForce RTX 4090 Gaming X Trio", "MSI GeForce RTX 5060 Ti Ventus 2X",
            "MSI GeForce RTX 5070 Ventus 3X", "MSI GeForce RTX 5080 Ventus 3X",
        ],
        "Gigabyte": [
            "Gigabyte GeForce GTX 1650 D6 OC", "Gigabyte GeForce RTX 3050 Eagle", "Gigabyte GeForce RTX 3060 Eagle 12 ГБ",
            "Gigabyte GeForce RTX 3060 Ti Eagle", "Gigabyte GeForce RTX 4060 Eagle", "Gigabyte GeForce RTX 4060 Ti Eagle",
            "Gigabyte GeForce RTX 4070 Eagle", "Gigabyte GeForce RTX 4070 Super Eagle", "Gigabyte GeForce RTX 4070 Ti Super Eagle",
            "Gigabyte GeForce RTX 4080 Super Eagle", "Gigabyte GeForce RTX 4090 Gaming OC", "Gigabyte GeForce RTX 5060 Ti Eagle",
            "Gigabyte GeForce RTX 5070 Eagle", "Gigabyte GeForce RTX 5080 Eagle",
        ],
        "ASUS": [
            "ASUS GeForce GTX 1650 Phoenix", "ASUS GeForce RTX 3050 Dual", "ASUS GeForce RTX 3060 Dual 12 ГБ",
            "ASUS GeForce RTX 3060 Ti Dual", "ASUS GeForce RTX 4060 Dual", "ASUS GeForce RTX 4060 Ti Dual",
            "ASUS GeForce RTX 4070 Dual", "ASUS GeForce RTX 4070 Super Dual", "ASUS GeForce RTX 4070 Ti Super TUF",
            "ASUS GeForce RTX 4080 Super TUF", "ASUS GeForce RTX 4090 TUF", "ASUS GeForce RTX 5060 Ti Dual",
            "ASUS GeForce RTX 5070 TUF", "ASUS GeForce RTX 5080 TUF",
        ],
    },
    "psu": {
        "DeepCool": [
            "DeepCool PF450 450 Вт", "DeepCool PF550 550 Вт", "DeepCool PF650 650 Вт",
            "DeepCool PF750 750 Вт", "DeepCool PK550D 550 Вт", "DeepCool PK650D 650 Вт",
            "DeepCool PK750D 750 Вт", "DeepCool PN650M 650 Вт", "DeepCool PN750M 750 Вт",
            "DeepCool PM650D 650 Вт", "DeepCool PX850G 850 Вт", "DeepCool PX1000G 1000 Вт",
        ],
        "Corsair": [
            "Corsair CV450 450 Вт", "Corsair CV550 550 Вт", "Corsair CV650 650 Вт",
            "Corsair CX550M 550 Вт", "Corsair CX650M 650 Вт", "Corsair CX750M 750 Вт",
            "Corsair RM650e 650 Вт", "Corsair RM750e 750 Вт", "Corsair RM850e 850 Вт",
            "Corsair RM1000e 1000 Вт", "Corsair HX1000i 1000 Вт", "Corsair RM1200x SHIFT 1200 Вт",
        ],
        "be quiet!": [
            "be quiet! System Power 9 400 Вт", "be quiet! System Power 9 500 Вт", "be quiet! System Power 9 600 Вт",
            "be quiet! Pure Power 11 500 Вт", "be quiet! Pure Power 11 600 Вт", "be quiet! Pure Power 11 700 Вт",
            "be quiet! Straight Power 11 650 Вт", "be quiet! Straight Power 11 750 Вт", "be quiet! Dark Power 13 850 Вт",
            "be quiet! Pure Power 12 M 650 Вт", "be quiet! Pure Power 12 M 850 Вт", "be quiet! Straight Power 12 1000 Вт",
        ],
        "Seasonic": [
            "Seasonic S12III 500 Вт", "Seasonic S12III 550 Вт", "Seasonic S12III 650 Вт",
            "Seasonic Focus GX-550 550 Вт", "Seasonic Focus GX-650 650 Вт", "Seasonic Focus GX-750 750 Вт",
            "Seasonic Focus GX-850 850 Вт", "Seasonic Focus GX-1000 1000 Вт", "Seasonic Prime GX-650 650 Вт",
            "Seasonic Prime GX-750 750 Вт", "Seasonic Prime PX-850 850 Вт", "Seasonic Vertex GX-1000 1000 Вт",
        ],
    },
    "case": {
        "DeepCool": [
            "DeepCool CH510", "DeepCool CH560", "DeepCool CH560 Digital", "DeepCool CK560",
            "DeepCool CC560", "DeepCool CC360", "DeepCool MATREXX 55 Mesh", "DeepCool MATREXX 55 V4",
            "DeepCool MATREXX 50 ADD-RGB 4F", "DeepCool MACUBE 110", "DeepCool POP AIR", "DeepCool CH370",
            "DeepCool CG540", "DeepCool CH690 Digital", "DeepCool MORPHEUS",
        ],
        "Zalman": [
            "Zalman i3 Neo", "Zalman i3 TG", "Zalman S2", "Zalman S4 Plus", "Zalman N5 MF",
            "Zalman N4", "Zalman P10", "Zalman M2 Mini", "Zalman M3 Plus", "Zalman T8",
            "Zalman ZM-T6", "Zalman Z9 Iceberg", "Zalman Z7 Neo", "Zalman i4 TG",
        ],
        "NZXT": [
            "NZXT H5 Flow", "NZXT H5 Elite", "NZXT H7 Flow", "NZXT H7 Elite", "NZXT H9 Flow",
            "NZXT H9 Elite", "NZXT H510", "NZXT H510 Flow", "NZXT H511 Flow", "NZXT H210",
            "NZXT H210i", "NZXT H400i", "NZXT H700", "NZXT H710",
        ],
        "Lian Li": [
            "Lian Li Lancool 216", "Lian Li Lancool 216 RGB", "Lian Li Lancool 205 Mesh",
            "Lian Li Lancool III", "Lian Li O11 Dynamic EVO", "Lian Li O11 Dynamic EVO XL",
            "Lian Li O11 Air Mini", "Lian Li O11 Mini", "Lian Li A4-H2O", "Lian Li Q58",
            "Lian Li A3-mATX", "Lian Li PC-O11 Dynamic", "Lian Li Lancool 215", "Lian Li Uni Fan SL120",
        ],
    },
    "storage": {
        "Samsung": [
            "Samsung 870 EVO 250 ГБ SATA", "Samsung 870 EVO 500 ГБ SATA", "Samsung 870 EVO 1 ТБ SATA",
            "Samsung 870 EVO 2 ТБ SATA", "Samsung 870 QVO 1 ТБ SATA", "Samsung 980 500 ГБ NVMe",
            "Samsung 980 1 ТБ NVMe", "Samsung 980 PRO 500 ГБ NVMe", "Samsung 980 PRO 1 ТБ NVMe",
            "Samsung 980 PRO 2 ТБ NVMe", "Samsung 990 PRO 1 ТБ NVMe", "Samsung 990 PRO 2 ТБ NVMe",
            "Samsung 990 EVO 1 ТБ NVMe", "Samsung 990 EVO Plus 2 ТБ NVMe", "Samsung PM9A1 512 ГБ NVMe",
        ],
        "Kingston": [
            "Kingston A400 240 ГБ SATA", "Kingston A400 480 ГБ SATA", "Kingston A400 960 ГБ SATA",
            "Kingston NV2 500 ГБ NVMe", "Kingston NV2 1 ТБ NVMe", "Kingston NV2 2 ТБ NVMe",
            "Kingston NV3 1 ТБ NVMe", "Kingston NV3 2 ТБ NVMe", "Kingston KC3000 512 ГБ NVMe",
            "Kingston KC3000 1 ТБ NVMe", "Kingston KC3000 2 ТБ NVMe", "Kingston Fury Renegade 1 ТБ NVMe",
            "Kingston Fury Renegade 2 ТБ NVMe", "Kingston DC600M 960 ГБ SATA",
        ],
        "WD": [
            "WD Green SN350 240 ГБ NVMe", "WD Green SN350 480 ГБ NVMe", "WD Blue SN570 500 ГБ NVMe",
            "WD Blue SN570 1 ТБ NVMe", "WD Blue SN580 1 ТБ NVMe", "WD Blue SN580 2 ТБ NVMe",
            "WD Black SN770 500 ГБ NVMe", "WD Black SN770 1 ТБ NVMe", "WD Black SN770 2 ТБ NVMe",
            "WD Black SN850X 1 ТБ NVMe", "WD Black SN850X 2 ТБ NVMe", "WD Black SN850X 4 ТБ NVMe",
            "WD Red SA500 1 ТБ SATA", "WD Blue SA510 1 ТБ SATA",
        ],
        "Crucial": [
            "Crucial BX500 240 ГБ SATA", "Crucial BX500 480 ГБ SATA", "Crucial BX500 1 ТБ SATA",
            "Crucial MX500 500 ГБ SATA", "Crucial MX500 1 ТБ SATA", "Crucial MX500 2 ТБ SATA",
            "Crucial P3 500 ГБ NVMe", "Crucial P3 1 ТБ NVMe", "Crucial P3 2 ТБ NVMe",
            "Crucial P3 Plus 1 ТБ NVMe", "Crucial P3 Plus 2 ТБ NVMe", "Crucial P5 Plus 1 ТБ NVMe",
            "Crucial T500 1 ТБ NVMe", "Crucial T700 2 ТБ NVMe",
        ],
    },
    "cooler": {
        "ID-COOLING": [
            "ID-COOLING SE-214-XT", "ID-COOLING SE-224-XT", "ID-COOLING SE-225-XT",
            "ID-COOLING SE-226-XT", "ID-COOLING SE-914-XT", "ID-COOLING SE-903-SD",
            "ID-COOLING FROZN A410", "ID-COOLING FROZN A620", "ID-COOLING ZOOMFLOW 240",
            "ID-COOLING ZOOMFLOW 360", "ID-COOLING IS-40X V3", "ID-COOLING IS-50X",
            "ID-COOLING FX240 PRO", "ID-COOLING FX360 PRO",
        ],
        "Thermalright": [
            "Thermalright Assassin X 120 Refined SE", "Thermalright Assassin King 120 SE",
            "Thermalright Peerless Assassin 120 SE", "Thermalright Peerless Assassin 120",
            "Thermalright Phantom Spirit 120 SE", "Thermalright Phantom Spirit 120 EVO",
            "Thermalright Burst Assassin 120", "Thermalright True Spirit 120M",
            "Thermalright Silver Soul 110", "Thermalright Aqua Elite 240 V3",
            "Thermalright Frozen Notte 240", "Thermalright Frozen Prism 360",
            "Thermalright Peerless Assassin 90 SE", "Thermalright AXP90-X47",
        ],
        "Noctua": [
            "Noctua NH-D15", "Noctua NH-D15 chromax.black", "Noctua NH-U12S redux",
            "Noctua NH-U12A", "Noctua NH-U14S", "Noctua NH-L9i", "Noctua NH-L9a-AM4",
            "Noctua NH-L12S", "Noctua NH-P1", "Noctua NH-U9S", "Noctua NH-D12L",
            "Noctua NH-D9L", "Noctua NH-U12S chromax.black", "Noctua NH-D15 SE-AM4",
        ],
        "DeepCool": [
            "DeepCool AK400", "DeepCool AK400 ZERO DARK", "DeepCool AK500", "DeepCool AK620",
            "DeepCool AK620 ZERO DARK", "DeepCool AK500 ZERO DARK", "DeepCool AG400",
            "DeepCool AG500", "DeepCool LE500", "DeepCool LE720", "DeepCool LT520",
            "DeepCool LT720", "DeepCool LS520 SE", "DeepCool LS720 SE",
        ],
    },
}

CATEGORY_NAMES = {
    "cpu": "Процессор", "motherboard": "Материнская плата", "memory": "Оперативная память",
    "gpu": "Видеокарта", "psu": "Блок питания", "case": "Корпус", "storage": "Накопитель",
    "cooler": "Кулер",
}


def pick_name(category: str, brand: str, used: dict[str, int]) -> str:
    pool = NAMES.get(category, {}).get(brand, [])
    if not pool:
        # бренд не из списка — берём любой пул категории
        pools = NAMES.get(category, {})
        pool = next(iter(pools.values()), [])
    if not pool:
        return f"{brand} {CATEGORY_NAMES.get(category, category)}"
    key = f"{category}:{brand}"
    idx = used.get(key, 0)
    used[key] = idx + 1
    if idx < len(pool):
        return pool[idx]
    # если вариантов больше, чем реальных моделей — нумеруем поколение
    return f"{pool[idx % len(pool)]} (Gen {idx // len(pool) + 1})"


def main() -> int:
    log: list[str] = []

    def p(msg: str) -> None:
        log.append(msg)
        print(msg)

    c = httpx.Client(base_url=API, timeout=30)
    comps: list[dict] = []
    for off in range(0, 5000, 500):
        r = c.get(f"/api/v1/components?limit=500&offset={off}", headers=H)
        r.raise_for_status()
        page = r.json()
        if not page:
            break
        comps.extend(page)
    p(f"всего комплектующих: {len(comps)}")

    gen = [x for x in comps if "#" in (x.get("name") or "")]
    p(f"требуют переименования: {len(gen)}")

    used: dict[str, int] = {}
    renamed = 0
    failed = 0
    for x in gen:
        new_name = pick_name(x["category"], x.get("brand") or "", used)
        r = c.patch(f"/api/v1/components/{x['id']}", headers=H, json={"name": new_name})
        if r.status_code == 200:
            renamed += 1
        else:
            failed += 1
            if failed <= 10:
                p(f"[FAIL] {x['sku']}: {r.status_code} {r.text[:120]}")
    p(f"переименовано: {renamed}, ошибок: {failed}")

    # примеры
    r = c.get("/api/v1/components?limit=8&offset=0", headers=H)
    for x in r.json():
        p(f"  {x['sku']}: {x['name']}")

    ok = failed == 0
    p("")
    p(f"ИТОГО: {'OK' if ok else 'FAIL'} — переименовано {renamed} из {len(gen)}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(log), encoding="utf-8")
    print(f"\nОтчёт: {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
