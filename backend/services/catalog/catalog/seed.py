"""Seed data: compatibility rule dictionary and demo components.

Rules (versioned dictionary, section 1.2.2):
  requires_spec cpu.socket == motherboard.socket
  fits_spec     memory.ram_type fits motherboard.ram_types
  fits_spec     memory.form_factor fits motherboard.memory_form_factors
  fits_spec     motherboard.form_factor fits case.form_factors
  fits_spec     cpu.socket fits cooler.sockets
  fits_spec     case.form_factors fits... (reverse rule is expressed as motherboard->case)
  numeric_min   psu.watt >= cpu.tdp + gpu.tdp + base_overhead
  fits_spec     gpu.length_mm <= case.gpu_max_length_mm (numeric compare)
  fits_spec     cooler.height_mm <= case.cooler_max_height_mm
Any category pair not covered by a rule produces COMPATIBILITY_UNKNOWN -> manual review.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CompatibilityRule, Component

logger = logging.getLogger("catalog.seed")

DEFAULT_RULES: list[dict] = [
    {"kind": "requires_spec", "category_a": "cpu", "category_b": "motherboard",
     "params": {"spec": "socket"}, "description": "Сокет CPU должен совпадать с сокетом материнской платы"},
    {"kind": "fits_spec", "category_a": "memory", "category_b": "motherboard",
     "params": {"spec": "ram_type", "list_spec": "ram_types"}, "description": "Тип памяти должен поддерживаться платой"},
    {"kind": "fits_spec", "category_a": "memory", "category_b": "motherboard",
     "params": {"spec": "form_factor", "list_spec": "memory_form_factors"}, "description": "Форм-фактор модуля памяти"},
    {"kind": "fits_spec", "category_a": "motherboard", "category_b": "case",
     "params": {"spec": "form_factor", "list_spec": "form_factors"}, "description": "Форм-фактор платы должен помещаться в корпус"},
    {"kind": "fits_spec", "category_a": "cpu", "category_b": "cooler",
     "params": {"spec": "socket", "list_spec": "sockets"}, "description": "Кулер должен поддерживать сокет CPU"},
    {"kind": "numeric_min", "category_a": "psu", "category_b": "cpu",
     "params": {"spec_a": "watt", "spec_b": "tdp", "overhead_watt": 100, "other_category": "gpu",
                "other_spec": "tdp"}, "description": "Мощность БП >= TDP CPU + TDP GPU + 100 Вт"},
    {"kind": "numeric_min", "category_a": "case", "category_b": "gpu",
     "params": {"spec_a": "gpu_max_length_mm", "spec_b": "length_mm", "op": "max_ge"},
     "description": "Длина видеокарты не должна превышать допустимую в корпусе"},
    {"kind": "numeric_min", "category_a": "case", "category_b": "cooler",
     "params": {"spec_a": "cooler_max_height_mm", "spec_b": "height_mm", "op": "max_ge"},
     "description": "Высота кулера не должна превышать допустимую в корпусе"},
]

DEMO_COMPONENTS: list[dict] = [
    # CPUs
    {"sku": "CPU-5600", "name": "AMD Ryzen 5 5600", "category": "cpu", "brand": "AMD",
     "specs": {"socket": "AM4", "tdp": 65, "cores": 6, "threads": 12, "base_ghz": 3.5}, "price": 1200000},
    {"sku": "CPU-7600", "name": "AMD Ryzen 5 7600", "category": "cpu", "brand": "AMD",
     "specs": {"socket": "AM5", "tdp": 65, "cores": 6, "threads": 12, "base_ghz": 3.8}, "price": 1850000},
    {"sku": "CPU-12400F", "name": "Intel Core i5-12400F", "category": "cpu", "brand": "Intel",
     "specs": {"socket": "LGA1700", "tdp": 65, "cores": 6, "threads": 12, "base_ghz": 2.5}, "price": 1150000},
    # Motherboards
    {"sku": "MB-B550M", "name": "MSI B550M PRO", "category": "motherboard", "brand": "MSI",
     "specs": {"socket": "AM4", "form_factor": "mATX", "ram_types": ["DDR4"],
               "memory_form_factors": ["DIMM"], "ram_slots": 4}, "price": 950000},
    {"sku": "MB-B650M", "name": "ASUS B650M PLUS", "category": "motherboard", "brand": "ASUS",
     "specs": {"socket": "AM5", "form_factor": "mATX", "ram_types": ["DDR5"],
               "memory_form_factors": ["DIMM"], "ram_slots": 4}, "price": 1450000},
    {"sku": "MB-B660M", "name": "Gigabyte B660M DS3H", "category": "motherboard", "brand": "Gigabyte",
     "specs": {"socket": "LGA1700", "form_factor": "mATX", "ram_types": ["DDR4"],
               "memory_form_factors": ["DIMM"], "ram_slots": 4}, "price": 1050000},
    # Memory
    {"sku": "RAM-16-DDR4", "name": "Kingston FURY 16GB DDR4-3200", "category": "memory", "brand": "Kingston",
     "specs": {"ram_type": "DDR4", "form_factor": "DIMM", "capacity_gb": 16, "speed_mhz": 3200}, "price": 450000},
    {"sku": "RAM-32-DDR4", "name": "Kingston FURY 32GB DDR4-3200", "category": "memory", "brand": "Kingston",
     "specs": {"ram_type": "DDR4", "form_factor": "DIMM", "capacity_gb": 32, "speed_mhz": 3200}, "price": 820000},
    {"sku": "RAM-16-DDR5", "name": "Crucial 16GB DDR5-5600", "category": "memory", "brand": "Crucial",
     "specs": {"ram_type": "DDR5", "form_factor": "DIMM", "capacity_gb": 16, "speed_mhz": 5600}, "price": 620000},
    {"sku": "RAM-32-DDR5", "name": "Crucial 32GB DDR5-5600", "category": "memory", "brand": "Crucial",
     "specs": {"ram_type": "DDR5", "form_factor": "DIMM", "capacity_gb": 32, "speed_mhz": 5600}, "price": 1150000},
    # GPUs
    {"sku": "GPU-4060", "name": "GeForce RTX 4060 8GB", "category": "gpu", "brand": "Palit",
     "specs": {"tdp": 115, "length_mm": 240, "vram_gb": 8}, "price": 3500000},
    {"sku": "GPU-4060TI", "name": "GeForce RTX 4060 Ti 16GB", "category": "gpu", "brand": "MSI",
     "specs": {"tdp": 165, "length_mm": 330, "vram_gb": 16}, "price": 5200000},
    {"sku": "GPU-IGPU", "name": "Встроенная графика", "category": "gpu", "brand": "—",
     "specs": {"tdp": 0, "length_mm": 0, "vram_gb": 0}, "price": 0},
    # PSU
    {"sku": "PSU-550", "name": "БП 550W 80+ Bronze", "category": "psu", "brand": "DeepCool",
     "specs": {"watt": 550, "efficiency": "80+ Bronze"}, "price": 550000},
    {"sku": "PSU-750", "name": "БП 750W 80+ Gold", "category": "psu", "brand": "Corsair",
     "specs": {"watt": 750, "efficiency": "80+ Gold"}, "price": 950000},
    # Cases
    {"sku": "CASE-MINI", "name": "Корпус Mini-Tower mATX", "category": "case", "brand": "Zalman",
     "specs": {"form_factors": ["mATX", "Mini-ITX"], "gpu_max_length_mm": 260, "cooler_max_height_mm": 150},
     "price": 450000},
    {"sku": "CASE-TOWER", "name": "Корпус Mid-Tower ATX", "category": "case", "brand": "DeepCool",
     "specs": {"form_factors": ["ATX", "mATX", "Mini-ITX"], "gpu_max_length_mm": 340, "cooler_max_height_mm": 165},
     "price": 750000},
    # Coolers
    {"sku": "COOL-STOCK", "name": "Башенный кулер 120мм", "category": "cooler", "brand": "ID-COOLING",
     "specs": {"sockets": ["AM4", "AM5", "LGA1700"], "height_mm": 150, "tdp_max": 150}, "price": 250000},
    {"sku": "COOL-TOWER", "name": "Двухбашенный кулер 140мм", "category": "cooler", "brand": "Thermalright",
     "specs": {"sockets": ["AM4", "AM5", "LGA1700"], "height_mm": 160, "tdp_max": 250}, "price": 550000},
    # Storage
    {"sku": "SSD-512", "name": "SSD NVMe 512GB", "category": "storage", "brand": "Samsung",
     "specs": {"type": "NVMe", "capacity_gb": 512, "interface": "PCIe 4.0"}, "price": 600000},
    {"sku": "SSD-1TB", "name": "SSD NVMe 1TB", "category": "storage", "brand": "Samsung",
     "specs": {"type": "NVMe", "capacity_gb": 1024, "interface": "PCIe 4.0"}, "price": 950000},
]


async def seed_compatibility_rules(session: AsyncSession) -> int:
    count = len((await session.execute(select(CompatibilityRule))).scalars().all())
    if count > 0:
        return 0
    for r in DEFAULT_RULES:
        session.add(CompatibilityRule(**r, version=1, is_active=True))
    await session.commit()
    return len(DEFAULT_RULES)


async def seed_demo_components(session: AsyncSession) -> int:
    count = len((await session.execute(select(Component))).scalars().all())
    if count > 0:
        return 0
    for c in DEMO_COMPONENTS:
        session.add(Component(**c, price_version=1))
    await session.commit()
    return len(DEMO_COMPONENTS)


async def on_startup(svc) -> None:
    from sqlalchemy import text

    try:
        async with svc.session_factory() as session:
            # Table may not exist yet when migrations have not been run on first boot
            await session.execute(text("SELECT 1 FROM compatibility_rules LIMIT 1"))
            n = await seed_compatibility_rules(session)
            if n:
                logger.info("seeded %s compatibility rules", n)
            if svc.settings.seed_demo_data:
                m = await seed_demo_components(session)
                if m:
                    logger.info("seeded %s demo components", m)
    except Exception as exc:  # noqa: BLE001
        logger.debug("seed skipped: %s", exc)
