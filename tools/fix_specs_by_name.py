"""Приведение характеристик комплектующих в соответствие с реальными названиями.

После переименования (rename_components_real.py) у позиций остались случайные specs:
например, «AMD Ryzen 5 5500» мог получить socket=LGA1700, а «ASRock A620M» — AM4.
Скрипт пересчитывает specs по названию модели:
  - cpu: socket (AM4/AM5/LGA1700), cores/threads, tdp, base_ghz;
  - motherboard: socket, ram_types, form_factor;
  - memory: ram_type (DDR4/DDR5), capacity_gb, speed_mhz;
  - gpu: vram_gb, tdp, length_mm;
  - psu: watt, efficiency;
  - case: form_factors, gpu_max_length_mm, cooler_max_height_mm;
  - storage: type, interface, capacity_gb;
  - cooler: sockets, tdp_max, height_mm.
Запуск:  C:\\...\\backend\\.venv\\Scripts\\python.exe tools\\fix_specs_by_name.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import httpx

API = "http://127.0.0.1:8090"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "fix_specs_result.txt"
H = {"X-Debug-User": "admin", "X-Debug-Roles": "admin"}


def cpu_specs(name: str) -> dict:
    n = name.upper()
    if "RYZEN" in n:
        m = re.search(r"RYZEN\s*([3579])\s*(\d{4})", n)
        series = int(m.group(2)[:1]) if m else 5
        socket = "AM5" if series >= 7 else "AM4"
        tier = int(m.group(1)) if m else 5
        cores = {3: 4, 5: 6, 7: 8, 9: 12}[tier]
        threads = cores * 2
        tdp = 65
        ghz = 3.5
        if "X3D" in n:
            tdp = 105
        return {"socket": socket, "cores": cores, "threads": threads, "tdp": tdp, "base_ghz": ghz}
    # Intel
    m = re.search(r"I([3579])-(\d{4,5})", n)
    tier = int(m.group(1)) if m else 5
    model = int(m.group(2)) if m else 12400
    cores = {3: 4, 5: 6, 7: 8, 9: 16}[tier]
    if tier == 5 and model >= 12600:
        cores = 10
    if tier == 7 and model >= 12700:
        cores = 12
    if tier == 9:
        cores = 16
    tdp = 65 if (model % 1000) < 600 else 125
    if "K" in n or "KF" in n:
        tdp = 125
    return {"socket": "LGA1700", "cores": cores, "threads": cores * 2, "tdp": tdp, "base_ghz": 3.6}


def motherboard_specs(name: str) -> dict:
    n = name.upper()
    # чипсет определяет сокет и тип памяти
    if re.search(r"\b[ABX]?[56789]\d{2}[A-Z]?\b", n) and ("B550" in n or "B450" in n or "A520" in n):
        socket, ram = "AM4", ["DDR4"]
    elif any(k in n for k in ("B650", "B650E", "X670", "X670E", "A620")):
        socket, ram = "AM5", ["DDR5"]
    else:
        socket = "LGA1700"
        ram = ["DDR4"] if ("D4" in n or "DDR4" in n or "B660M-PLUS D4" in n) else ["DDR5"]
    ff = "mATX" if re.search(r"M[- ]|M[A-Z]?\b|M\.2|M-K|M-E|M-P|M-A|M-H|M-S|M-D", n) and "M-" in n or "M." in n else "ATX"
    if "ITX" in n:
        ff = "Mini-ITX"
    elif re.search(r"[A-Z]M[- ]", n) or re.search(r"M\d", n):
        ff = "mATX"
    return {"socket": socket, "ram_slots": 4, "ram_types": ram, "form_factor": ff,
            "memory_form_factors": ["DIMM"]}


def memory_specs(name: str) -> dict:
    n = name.upper()
    ram = "DDR5" if "DDR5" in n else "DDR4"
    m = re.search(r"(\d+)\s*ГБ", name)
    cap = int(m.group(1)) if m else 16
    m2 = re.search(r"DDR[45]-(\d{4})", n)
    speed = int(m2.group(1)) if m2 else (5600 if ram == "DDR5" else 3200)
    return {"ram_type": ram, "capacity_gb": cap, "speed_mhz": speed, "form_factor": "DIMM"}


def gpu_specs(name: str) -> dict:
    n = name.upper()
    vram, tdp, length = 8, 115, 240
    if "RTX 4090" in n:
        vram, tdp, length = 24, 450, 336
    elif "RTX 4080" in n:
        vram, tdp, length = 16, 320, 310
    elif "RTX 4070 TI" in n:
        vram, tdp, length = 16, 285, 305
    elif "RTX 4070" in n:
        vram, tdp, length = 12, 200, 280
    elif "RTX 4060 TI" in n:
        vram, tdp, length = 16, 165, 250
    elif "RTX 4060" in n:
        vram, tdp, length = 8, 115, 240
    elif "RTX 3060 TI" in n:
        vram, tdp, length = 8, 200, 240
    elif "RTX 3060" in n:
        vram, tdp, length = 12, 170, 240
    elif "RTX 3050" in n:
        vram, tdp, length = 8, 130, 200
    elif "RTX 5080" in n:
        vram, tdp, length = 16, 360, 320
    elif "RTX 5070" in n:
        vram, tdp, length = 12, 250, 300
    elif "RTX 5060 TI" in n:
        vram, tdp, length = 16, 180, 260
    elif "GTX 1650" in n:
        vram, tdp, length = 4, 75, 200
    return {"vram_gb": vram, "tdp": tdp, "length_mm": length}


def psu_specs(name: str) -> dict:
    m = re.search(r"(\d{3,4})\s*Вт", name)
    watt = int(m.group(1)) if m else 550
    eff = "80+ Gold" if any(k in name for k in ("RM", "Focus", "Straight Power", "Dark Power", "Prime", "Vertex", "HX")) else "80+ Bronze"
    if any(k in name for k in ("Platinum", "Titanium")):
        eff = "80+ Platinum"
    return {"watt": watt, "efficiency": eff}


def case_specs(name: str) -> dict:
    n = name.upper()
    gpu_max, cooler_max = 340, 165
    if "MINI" in n or "H2O" in n or "Q58" in n or "A4" in n:
        gpu_max, cooler_max = 300, 70
    elif "H210" in n or "MATREXX 50" in n or "M2" in n:
        gpu_max, cooler_max = 300, 160
    if "Lancool 216" in name or "O11" in name:
        gpu_max, cooler_max = 380, 180
    ff = ["ATX", "mATX", "Mini-ITX"]
    if "MINI" in n or "ITX" in n:
        ff = ["mATX", "Mini-ITX"]
    return {"form_factors": ff, "gpu_max_length_mm": gpu_max, "cooler_max_height_mm": cooler_max}


def storage_specs(name: str) -> dict:
    n = name.upper()
    typ = "SATA SSD" if "SATA" in n else "NVMe"
    iface = "SATA" if typ == "SATA SSD" else ("PCIe 4.0" if any(k in n for k in ("PRO", "SN850", "KC3000", "T500", "T700", "990")) else "PCIe 3.0")
    m = re.search(r"(\d+)\s*(ГБ|ТБ)", name)
    cap = 512
    if m:
        cap = int(m.group(1)) * (1024 if m.group(2) == "ТБ" else 1)
    return {"type": typ, "interface": iface, "capacity_gb": cap}


def cooler_specs(name: str) -> dict:
    n = name.upper()
    tdp_max = 150
    if any(k in n for k in ("NH-D15", "PEERLESS", "AK620", "PHANTOM SPIRIT", "AK500", "NH-U12A", "ASSASSIN")):
        tdp_max = 250
    if any(k in n for k in ("L9", "L12", "IS-40", "IS-50", "AXP90")):
        tdp_max = 100
    height = 160
    if any(k in n for k in ("L9", "L12", "AXP90", "IS-40", "IS-50")):
        height = 70
    return {"sockets": ["AM4", "AM5", "LGA1700"], "tdp_max": tdp_max, "height_mm": height}


FIXERS = {
    "cpu": cpu_specs, "motherboard": motherboard_specs, "memory": memory_specs,
    "gpu": gpu_specs, "psu": psu_specs, "case": case_specs, "storage": storage_specs,
    "cooler": cooler_specs,
}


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

    fixed = 0
    failed = 0
    for x in comps:
        fixer = FIXERS.get(x["category"])
        if not fixer:
            continue
        new_specs = fixer(x["name"])
        if new_specs == (x.get("specs") or {}):
            continue
        r = c.patch(f"/api/v1/components/{x['id']}", headers=H, json={"specs": new_specs})
        if r.status_code == 200:
            fixed += 1
        else:
            failed += 1
            if failed <= 10:
                p(f"[FAIL] {x['sku']}: {r.status_code} {r.text[:120]}")
    p(f"исправлено specs: {fixed}, ошибок: {failed}")

    ok = failed == 0
    p("")
    p(f"ИТОГО: {'OK' if ok else 'FAIL'}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(log), encoding="utf-8")
    print(f"\nОтчёт: {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
