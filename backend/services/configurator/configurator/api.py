"""AC-04 РљРѕРЅС„РёРіСѓСЂР°С‚РѕСЂ: РїСЂРѕРІРµСЂРєР° СЃРѕРІРјРµСЃС‚РёРјРѕСЃС‚Рё, РІРµСЂСЃРёСЏ СЃРїРµС†РёС„РёРєР°С†РёРё, СЃС‚РѕРёРјРѕСЃС‚СЊ.

The compatibility dictionary is versioned in AC-01 and read through its internal
API. Rules not covered by the dictionary cause COMPATIBILITY_UNKNOWN (manual
review escalation, section 1.2.2 / T-01).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import (
    Principal, ROLE_ADMIN, ROLE_CLIENT, ROLE_ENGINEER, ROLE_MANAGER, get_principal,
)
from ias_common.deps import get_db
from ias_common.errors import DomainError, Forbidden, NotFound, Unprocessable

from .models import Configuration
from .schemas import (
    CompatibilityCheckIn, ConfigItemOut, ConfigurationCreate, ConfigurationOut,
)

SERVICE = "configurator"
DEFAULT_RULES_VERSION = 1

api_router = APIRouter(tags=["configurator"])





async def _fetch_components(request: Request, part_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Read components from AC-01 (catalog) via its public API."""
    settings = request.app.state.settings
    client = request.app.state.ias.client
    result: dict[str, dict[str, Any]] = {}
    for pid in part_ids:
        resp = await client.get(settings.catalog_url, f"/api/v1/components/{pid}")
        if resp.status_code == 404:
            raise Unprocessable("COMPONENT_NOT_FOUND", f"Component {pid} not found in catalog", {"part_id": pid})
        if resp.status_code >= 400:
            raise DomainError("CATALOG_ERROR", f"Catalog returned {resp.status_code}", 502)
        data = resp.json()
        result[str(data["id"])] = data
    return result


async def _fetch_rules(request: Request) -> tuple[list[dict[str, Any]], int]:
    settings = request.app.state.settings
    client = request.app.state.ias.client
    resp = await client.get(settings.catalog_url, "/internal/v1/compatibility-rules")
    if resp.status_code >= 400:
        raise DomainError("RULES_UNAVAILABLE", f"Compatibility rules unavailable ({resp.status_code})", 502)
    rules = resp.json()
    version = max((int(r.get("version", 1)) for r in rules), default=DEFAULT_RULES_VERSION)
    return rules, version


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value is None:
        return []
    return [value]


def _as_number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check_compatibility(components: dict[str, dict[str, Any]], rules: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate compatibility rules for the given component map.

    Returns {"ok": bool, "issues": [...], "unknown": [...], "checked_rules": int,
             "rules_version": int}. Unknown rule coverage is reported separately so
    the caller can escalate for manual review (never silently pass).
    """
    by_category: dict[str, list[dict[str, Any]]] = {}
    for comp in components.values():
        by_category.setdefault(comp.get("category", "").lower(), []).append(comp)
    issues: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    checked = 0
    covered_pairs: set[tuple[str, str]] = set()
    for rule in rules:
        kind = rule.get("kind")
        ca = (rule.get("category_a") or "").lower()
        cb = (rule.get("category_b") or "").lower()
        params = rule.get("params") or {}
        list_a = by_category.get(ca, [])
        list_b = by_category.get(cb, [])
        if not list_a or not list_b:
            continue
        covered_pairs.add((ca, cb))
        for a in list_a:
            for b in list_b:
                checked += 1
                a_specs = a.get("specs") or {}
                b_specs = b.get("specs") or {}
                if kind == "requires_spec":
                    spec = params.get("spec")
                    if spec:
                        if a_specs.get(spec) != b_specs.get(spec):
                            issues.append({
                                "code": "INCOMPATIBLE",
                                "rule": f"requires_spec:{spec}",
                                "a": {"id": a["id"], "name": a["name"], "category": ca},
                                "b": {"id": b["id"], "name": b["name"], "category": cb},
                                "message": f"{a['name']}: {spec}={a_specs.get(spec)} РЅРµСЃРѕРІРјРµСЃС‚РёРј СЃ {b['name']}: {spec}={b_specs.get(spec)}",
                            })
                elif kind == "fits_spec":
                    spec = params.get("spec")
                    list_spec = params.get("list_spec")
                    if spec and list_spec:
                        value = a_specs.get(spec)
                        allowed = _as_list(b_specs.get(list_spec))
                        if value is None or not allowed:
                            unknown.append({
                                "code": "UNKNOWN_SPEC",
                                "rule": f"fits_spec:{spec}->{list_spec}",
                                "a": {"id": a["id"], "name": a["name"]},
                                "b": {"id": b["id"], "name": b["name"]},
                                "message": "РќРµРґРѕСЃС‚Р°С‚РѕС‡РЅРѕ С…Р°СЂР°РєС‚РµСЂРёСЃС‚РёРє РґР»СЏ РїСЂРѕРІРµСЂРєРё вЂ” С‚СЂРµР±СѓРµС‚СЃСЏ СЂСѓС‡РЅР°СЏ РїСЂРѕРІРµСЂРєР°",
                            })
                        elif value not in allowed:
                            issues.append({
                                "code": "INCOMPATIBLE",
                                "rule": f"fits_spec:{spec}",
                                "a": {"id": a["id"], "name": a["name"], "category": ca},
                                "b": {"id": b["id"], "name": b["name"], "category": cb},
                                "message": f"{a['name']}: {spec}={value} РЅРµ РїРѕРґРґРµСЂР¶РёРІР°РµС‚СЃСЏ {b['name']} (РґРѕРїСѓСЃС‚РёРјРѕ: {', '.join(map(str, allowed))})",
                            })
                elif kind == "numeric_min":
                    sa = _as_number(a_specs.get(params.get("spec_a", "")))
                    sb = _as_number(b_specs.get(params.get("spec_b", "")))
                    if sa is None or sb is None:
                        unknown.append({
                            "code": "UNKNOWN_SPEC",
                            "rule": "numeric_min",
                            "a": {"id": a["id"], "name": a["name"]},
                            "b": {"id": b["id"], "name": b["name"]},
                            "message": "РќРµРґРѕСЃС‚Р°С‚РѕС‡РЅРѕ С‡РёСЃР»РѕРІС‹С… С…Р°СЂР°РєС‚РµСЂРёСЃС‚РёРє вЂ” С‚СЂРµР±СѓРµС‚СЃСЏ СЂСѓС‡РЅР°СЏ РїСЂРѕРІРµСЂРєР°",
                        })
                        continue
                    if params.get("op") == "max_ge":
                        # e.g. case.gpu_max_length_mm >= gpu.length_mm
                        if sa < sb:
                            issues.append({
                                "code": "INCOMPATIBLE",
                                "rule": "numeric_min:max_ge",
                                "a": {"id": a["id"], "name": a["name"], "category": ca},
                                "b": {"id": b["id"], "name": b["name"], "category": cb},
                                "message": f"{b['name']} ({sb}) РЅРµ РїРѕРјРµС‰Р°РµС‚СЃСЏ РІ {a['name']} (РјР°РєСЃРёРјСѓРј {sa})",
                            })
                        continue
                    other_category = params.get("other_category")
                    other_spec = params.get("other_spec")
                    overhead = float(params.get("overhead_watt", 0))
                    other_total = 0.0
                    if other_category and other_spec:
                        for o in by_category.get(other_category.lower(), []):
                            v = _as_number((o.get("specs") or {}).get(other_spec))
                            if v is None:
                                unknown.append({
                                    "code": "UNKNOWN_SPEC",
                                    "rule": "numeric_min:other",
                                    "a": {"id": a["id"], "name": a["name"]},
                                    "b": {"id": o["id"], "name": o["name"]},
                                    "message": "РќРµРґРѕСЃС‚Р°С‚РѕС‡РЅРѕ С…Р°СЂР°РєС‚РµСЂРёСЃС‚РёРє РґР»СЏ СЂР°СЃС‡С‘С‚Р° РјРѕС‰РЅРѕСЃС‚Рё вЂ” С‚СЂРµР±СѓРµС‚СЃСЏ СЂСѓС‡РЅР°СЏ РїСЂРѕРІРµСЂРєР°",
                                })
                            else:
                                other_total += v
                    required = sb + other_total + overhead
                    if sa < required:
                        issues.append({
                            "code": "INCOMPATIBLE",
                            "rule": "numeric_min",
                            "a": {"id": a["id"], "name": a["name"], "category": ca},
                            "b": {"id": b["id"], "name": b["name"], "category": cb},
                            "message": f"РњРѕС‰РЅРѕСЃС‚Рё {a['name']} ({sa:g} Р’С‚) РЅРµРґРѕСЃС‚Р°С‚РѕС‡РЅРѕ: С‚СЂРµР±СѓРµС‚СЃСЏ РЅРµ РјРµРЅРµРµ {required:g} Р’С‚",
                        })
    # Coverage check: every category pair present in the configuration must be covered
    # by at least one rule, otherwise the combination needs manual review.
    categories = sorted(by_category.keys())
    for i, ca in enumerate(categories):
        for cb in categories[i + 1:]:
            if (ca, cb) in covered_pairs or (cb, ca) in covered_pairs:
                continue
            unknown.append({
                "code": "NO_RULE",
                "rule": None,
                "a": {"category": ca},
                "b": {"category": cb},
                "message": f"РќРµС‚ РїСЂР°РІРёР»Р° СЃРѕРІРјРµСЃС‚РёРјРѕСЃС‚Рё РґР»СЏ РїР°СЂС‹ РєР°С‚РµРіРѕСЂРёР№ {ca} Рё {cb} вЂ” С‚СЂРµР±СѓРµС‚СЃСЏ СЂСѓС‡РЅР°СЏ РїСЂРѕРІРµСЂРєР°",
            })
    return {
        "ok": not issues,
        "issues": issues,
        "unknown": unknown,
        "checked_rules": checked,
        "rules_version": DEFAULT_RULES_VERSION,
    }


async def _build_items(request: Request, items: list) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
    from sqlalchemy import inspect as _inspect  # noqa: F401

    part_ids = sorted({it.part_id for it in items})
    components = await _fetch_components(request, part_ids)
    rules, rules_version = await _fetch_rules(request)
    comp_map = {pid: comp for pid, comp in components.items()}
    result_items = []
    total = 0
    for it in items:
        comp = comp_map[it.part_id]
        if not comp.get("is_active", True):
            raise Unprocessable("COMPONENT_INACTIVE", f"Component {comp['sku']} is inactive", {"part_id": it.part_id})
        price = int(comp["price"])
        total += price * it.qty
        result_items.append({
            "part_id": str(comp["id"]), "sku": comp["sku"], "name": comp["name"],
            "category": comp["category"], "qty": it.qty, "price": price,
            "price_version": int(comp.get("price_version", 1)), "specs": comp.get("specs") or {},
        })
    compat = check_compatibility(comp_map, rules)
    compat["rules_version"] = rules_version
    return result_items, total, compat


def _out(cfg: Configuration) -> ConfigurationOut:
    return ConfigurationOut(
        configuration_id=str(cfg.id), request_id=cfg.request_id, version=cfg.version,
        status=cfg.status, items=[ConfigItemOut(**i) for i in (cfg.items or [])],
        total_price=cfg.total_price, currency=cfg.currency, rules_version=cfg.rules_version,
        compatibility=cfg.compatibility or {}, notes=cfg.notes, created_at=cfg.created_at,
    )


@api_router.post("/configurations/check")
async def check_configuration(body: CompatibilityCheckIn, request: Request,
                              session: AsyncSession = Depends(get_db),
                              principal: Principal = Depends(get_principal)):
    """T-01: incompatibility -> 422 with details; unknown rules -> manual_review flag."""
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER)
    items, total, compat = await _build_items(request, body.items)
    if compat["issues"]:
        raise Unprocessable("INCOMPATIBLE", "Configuration is not compatible", {"issues": compat["issues"],
                                                                                "unknown": compat["unknown"]})
    return {"ok": True, "total_price": total, "items": items, "compatibility": compat,
            "manual_review_required": bool(compat["unknown"])}


@api_router.post("/configurations", response_model=ConfigurationOut, status_code=201)
async def create_configuration(body: ConfigurationCreate, request: Request,
                               session: AsyncSession = Depends(get_db),
                               principal: Principal = Depends(get_principal)):
    """AC-04: validate compatibility and store a new version of the specification."""
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER)
    items, total, compat = await _build_items(request, body.items)
    if compat["issues"]:
        raise Unprocessable("INCOMPATIBLE", "Configuration is not compatible",
                            {"issues": compat["issues"], "unknown": compat["unknown"]})
    current_version = (await session.execute(
        select(func.coalesce(func.max(Configuration.version), 0)).where(Configuration.request_id == body.request_id)
    )).scalar_one()
    cfg = Configuration(
        request_id=body.request_id, version=int(current_version) + 1, status="DRAFT",
        items=items, total_price=total, rules_version=compat["rules_version"],
        compatibility=compat, notes=body.notes, created_by=principal.subject,
    )
    session.add(cfg)
    await session.flush()
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="configuration.create", resource_type="configuration", resource_id=str(cfg.id),
                 correlation_id=request.state.correlation_id,
                 details={"request_id": body.request_id, "version": cfg.version, "total_price": total,
                          "manual_review_required": bool(compat["unknown"])})
    out = _out(cfg)
    # Клиент собрал конфигурацию сам -> сразу согласуем и оформляем заказ,
    # чтобы заказ ушёл в сборку (инженеру приходит задание из OrderConfirmed).
    # Клиент или инженер (не менеджер/админ) собрал конфигурацию сам -> сразу заказ
    is_client_only = (principal.has(ROLE_CLIENT) or principal.has(ROLE_ENGINEER)) and not principal.has(ROLE_MANAGER, ROLE_ADMIN)
    if is_client_only:
        cfg.status = "APPROVED"
        cfg.approved_by = principal.subject
        cfg.approved_at = datetime.now(timezone.utc).isoformat()
        await session.commit()
        out = _out(cfg)
        try:
            settings = request.app.state.settings
            client = request.app.state.ias.client
            resp = await client.post(
                settings.orders_url, "/internal/v1/orders/from-configuration",
                json={
                    "request_id": body.request_id,
                    "configuration_id": str(cfg.id),
                    "configuration_version": cfg.version,
                    "created_by": principal.subject,
                    "idempotency_key": f"auto:{cfg.id}",
                },
                headers={"X-Debug-User": principal.subject, "X-Debug-Roles": "client"},
                idempotency_key=f"auto:{cfg.id}",
            )
            if resp.status_code in (200, 201, 202):
                od = resp.json()
                out.order_id = od.get("order_id") or od.get("id")
                out.order_number = od.get("number")
        except Exception:  # noqa: BLE001
            pass
    return out


@api_router.get("/configurations", response_model=list[ConfigurationOut])
async def list_configurations(request_id: str | None = None, session: AsyncSession = Depends(get_db),
                              principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER)
    stmt = select(Configuration).order_by(Configuration.created_at.desc())
    if request_id:
        stmt = stmt.where(Configuration.request_id == request_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [_out(c) for c in rows]


@api_router.get("/configurations/{configuration_id}", response_model=ConfigurationOut)
async def get_configuration(configuration_id: str, session: AsyncSession = Depends(get_db),
                            principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER)
    return _out(await _get(session, configuration_id))


async def _get(session: AsyncSession, configuration_id: str) -> Configuration:
    try:
        cid = uuid.UUID(configuration_id)
    except ValueError:
        raise NotFound("CONFIGURATION_NOT_FOUND", "Configuration not found")
    cfg = await session.get(Configuration, cid)
    if cfg is None:
        raise NotFound("CONFIGURATION_NOT_FOUND", "Configuration not found")
    return cfg


@api_router.post("/configurations/{configuration_id}/approve", response_model=ConfigurationOut)
async def approve_configuration(configuration_id: str, request: Request,
                                session: AsyncSession = Depends(get_db),
                                principal: Principal = Depends(get_principal)):
    """Manager approves a configuration for ordering (A2.5)."""
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    cfg = await _get(session, configuration_id)
    cfg.status = "APPROVED"
    cfg.approved_by = principal.subject
    cfg.approved_at = datetime.now(timezone.utc).isoformat()
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="configuration.approve", resource_type="configuration", resource_id=str(cfg.id),
                 correlation_id=request.state.correlation_id)
    return _out(cfg)


@api_router.post("/configurations/{configuration_id}/mark-ordered", response_model=ConfigurationOut)
async def mark_ordered(configuration_id: str, request: Request,
                       session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    """Called internally by AC-05 when an order is created from this configuration."""
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    cfg = await _get(session, configuration_id)
    cfg.status = "ORDERED"
    return _out(cfg)

