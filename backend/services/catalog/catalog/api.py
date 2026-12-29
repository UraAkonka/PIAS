"""AC-01 Catalog API: components, price versions, compatibility rules."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import Principal, ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPPLY, get_principal
from ias_common.deps import get_db
from ias_common.errors import Conflict, NotFound, Unprocessable

from .models import CompatibilityRule, Component, PriceHistory
from .schemas import ComponentCreate, ComponentOut, ComponentUpdate, PriceUpdate, RuleCreate, RuleOut

SERVICE = "catalog"

api_router = APIRouter(tags=["catalog"])
internal_router = APIRouter(tags=["catalog-internal"])


def _out(comp: Component) -> ComponentOut:
    return ComponentOut(
        id=str(comp.id), sku=comp.sku, name=comp.name, category=comp.category, brand=comp.brand,
        specs=comp.specs or {}, price=comp.price, price_version=comp.price_version,
        currency=comp.currency, is_active=comp.is_active, description=comp.description,
    )


@api_router.get("/components", response_model=list[ComponentOut])
async def list_components(
    category: str | None = Query(None),
    search: str | None = Query(None),
    active_only: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db),
):
    stmt = select(Component)
    if active_only:
        stmt = stmt.where(Component.is_active.is_(True))
    if category:
        stmt = stmt.where(Component.category == category.lower())
    if search:
        like = f"%{search.lower()}%"
        stmt = stmt.where(func.lower(Component.name).like(like) | func.lower(Component.sku).like(like))
    stmt = stmt.order_by(Component.category, Component.name).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).scalars().all()
    return [_out(c) for c in rows]


@api_router.get("/components/{component_id}", response_model=ComponentOut)
async def get_component(component_id: str, session: AsyncSession = Depends(get_db)):
    comp = await _get(session, component_id)
    return _out(comp)


async def _get(session: AsyncSession, component_id: str) -> Component:
    try:
        cid = uuid.UUID(component_id)
    except ValueError:
        raise NotFound("COMPONENT_NOT_FOUND", "Component not found", {"id": component_id})
    comp = await session.get(Component, cid)
    if comp is None:
        raise NotFound("COMPONENT_NOT_FOUND", "Component not found", {"id": component_id})
    return comp


@api_router.post("/components", response_model=ComponentOut, status_code=201)
async def create_component(
    body: ComponentCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    principal.require(ROLE_SUPPLY, ROLE_ADMIN)
    existing = (await session.execute(select(Component).where(Component.sku == body.sku))).scalar_one_or_none()
    if existing is not None:
        raise Conflict("SKU_EXISTS", "Component with this SKU already exists", {"sku": body.sku})
    comp = Component(
        sku=body.sku, name=body.name, category=body.category, brand=body.brand,
        specs=body.specs, price=body.price, price_version=1, description=body.description,
    )
    session.add(comp)
    await session.flush()
    session.add(PriceHistory(component_id=str(comp.id), version=1, price=comp.price,
                             changed_by=principal.subject))
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="component.create", resource_type="component", resource_id=str(comp.id),
                 correlation_id=request.state.correlation_id, details={"sku": comp.sku})
    return _out(comp)


@api_router.patch("/components/{component_id}", response_model=ComponentOut)
async def update_component(
    component_id: str,
    body: ComponentUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    principal.require(ROLE_SUPPLY, ROLE_ADMIN)
    comp = await _get(session, component_id)
    changes: dict[str, Any] = {}
    for field in ("name", "brand", "specs", "description", "is_active"):
        value = getattr(body, field)
        if value is not None:
            setattr(comp, field, value)
            changes[field] = value if field != "specs" else "updated"
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="component.update", resource_type="component", resource_id=str(comp.id),
                 correlation_id=request.state.correlation_id, details=changes)
    return _out(comp)


@api_router.post("/components/{component_id}/price", response_model=ComponentOut)
async def update_price(
    component_id: str,
    body: PriceUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    """Set a new price; increments price_version and records price history."""
    principal.require(ROLE_SUPPLY, ROLE_ADMIN)
    comp = await _get(session, component_id)
    comp.price = body.price
    comp.price_version += 1
    session.add(PriceHistory(component_id=str(comp.id), version=comp.price_version, price=comp.price,
                             changed_by=principal.subject))
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="component.price_update", resource_type="component", resource_id=str(comp.id),
                 correlation_id=request.state.correlation_id,
                 details={"price": body.price, "price_version": comp.price_version})
    return _out(comp)


@api_router.get("/components/{component_id}/price-history")
async def price_history(component_id: str, session: AsyncSession = Depends(get_db)):
    comp = await _get(session, component_id)
    rows = (await session.execute(
        select(PriceHistory).where(PriceHistory.component_id == str(comp.id)).order_by(PriceHistory.version)
    )).scalars().all()
    return [
        {"version": r.version, "price": r.price, "currency": r.currency, "changed_at": r.changed_at,
         "changed_by": r.changed_by}
        for r in rows
    ]


# ----------------------------- Compatibility rules -----------------------------

@internal_router.get("/compatibility-rules", response_model=list[RuleOut])
async def list_rules(session: AsyncSession = Depends(get_db)):
    """Internal API used by AC-04 configurator (service token)."""
    rows = (await session.execute(
        select(CompatibilityRule).where(CompatibilityRule.is_active.is_(True)).order_by(CompatibilityRule.kind)
    )).scalars().all()
    return [
        RuleOut(id=str(r.id), kind=r.kind, category_a=r.category_a, category_b=r.category_b,
                params=r.params or {}, version=r.version, is_active=r.is_active, description=r.description)
        for r in rows
    ]


@api_router.get("/compatibility-rules", response_model=list[RuleOut])
async def list_rules_api(session: AsyncSession = Depends(get_db)):
    rows = (await session.execute(
        select(CompatibilityRule).where(CompatibilityRule.is_active.is_(True)).order_by(CompatibilityRule.kind)
    )).scalars().all()
    return [
        RuleOut(id=str(r.id), kind=r.kind, category_a=r.category_a, category_b=r.category_b,
                params=r.params or {}, version=r.version, is_active=r.is_active, description=r.description)
        for r in rows
    ]


@api_router.post("/compatibility-rules", response_model=RuleOut, status_code=201)
async def create_rule(
    body: RuleCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    principal.require(ROLE_ADMIN, ROLE_SUPPLY)
    rule = CompatibilityRule(
        kind=body.kind, category_a=body.category_a.lower(), category_b=body.category_b.lower(),
        params=body.params, version=body.version, description=body.description, updated_by=principal.subject,
    )
    session.add(rule)
    await session.flush()
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="rule.create", resource_type="compatibility_rule", resource_id=str(rule.id),
                 correlation_id=request.state.correlation_id,
                 details={"kind": rule.kind, "a": rule.category_a, "b": rule.category_b})
    return RuleOut(id=str(rule.id), kind=rule.kind, category_a=rule.category_a, category_b=rule.category_b,
                   params=rule.params or {}, version=rule.version, is_active=rule.is_active,
                   description=rule.description)


@api_router.delete("/compatibility-rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    principal.require(ROLE_ADMIN, ROLE_SUPPLY)
    try:
        rid = uuid.UUID(rule_id)
    except ValueError:
        raise NotFound("RULE_NOT_FOUND", "Rule not found")
    rule = await session.get(CompatibilityRule, rid)
    if rule is None:
        raise NotFound("RULE_NOT_FOUND", "Rule not found")
    rule.is_active = False
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="rule.disable", resource_type="compatibility_rule", resource_id=rule_id,
                 correlation_id=request.state.correlation_id)

