"""AC-07 РђРЅР°Р»РёС‚РёРєР° API: РѕС‚С‡С‘С‚С‹, KPI-01..KPI-08, РєРѕРЅС‚СЂРѕР»СЊ РєР°С‡РµСЃС‚РІР° ETL, СЃРІРµСЂРєР°."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import (
    Principal, ROLE_ADMIN, ROLE_ENGINEER, ROLE_MANAGER, ROLE_MANAGEMENT, ROLE_SUPPLY, get_principal,
)
from ias_common.deps import get_db
from ias_common.errors import NotFound

from . import etl
from .models import (
    DimDate, DimProduct, ETLRun, FactAssembly, FactOrder, FactOrderItem, FactRequest,
    FactStockSnapshot, OutboxEvent, QuarantineEvent,
)

logger = logging.getLogger("analytics")
SERVICE = "analytics"

api_router = APIRouter(tags=["analytics"])





def _na(value: float | int | None, reason: str) -> float | None:
    return None if value is None else value


def _freshness(session: AsyncSession):
    async def _run():
        return (await session.execute(select(func.max(ETLRun.finished_at)))).scalar_one_or_none()
    return _run


async def _actual_data_at(session: AsyncSession) -> dict[str, Any]:
    last_loaded = (await session.execute(select(func.max(OutboxEvent.applied_at)))).scalar_one_or_none()
    last_run = (await session.execute(select(ETLRun).order_by(ETLRun.id.desc()).limit(1))).scalar_one_or_none()
    return {
        "actual_data_at": last_loaded or (last_run.finished_at if last_run else None),
        "last_load": last_run.finished_at if last_run else None,
        "events_applied": (await session.execute(select(func.count()).select_from(OutboxEvent))).scalar_one(),
    }


async def _date_bounds(session: AsyncSession, date_from: str | None, date_to: str | None) -> tuple[int | None, int | None]:
    def parse(s: str | None) -> int | None:
        if not s:
            return None
        try:
            return int(s.replace("-", ""))
        except ValueError:
            return None
    return parse(date_from), parse(date_to)


# ------------------------------- Reports -------------------------------------

@api_router.get("/reports/sales")
async def report_sales(request: Request, date_from: str | None = None, date_to: str | None = None,
                       session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    """AC-07: sales aggregates with data freshness (section 2.7)."""
    principal.require(ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_MANAGER)
    df, dt = await _date_bounds(session, date_from, date_to)
    stmt = select(FactOrder)
    if df:
        stmt = stmt.where(FactOrder.date_key >= df)
    if dt:
        stmt = stmt.where(FactOrder.date_key <= dt)
    rows = (await session.execute(stmt)).scalars().all()
    completed = [r for r in rows if r.status == "COMPLETED"]
    revenue = sum(r.order_amount for r in completed)
    cost = sum(r.cost_amount for r in completed)
    confirmed = [r for r in rows if r.status in ("CONFIRMED", "COMPLETED")]
    confirmed_sum = sum(r.order_amount for r in confirmed)
    by_day: dict[int, dict[str, int]] = {}
    for r in completed:
        d = by_day.setdefault(r.date_key, {"revenue": 0, "orders": 0, "cost": 0})
        d["revenue"] += r.order_amount
        d["cost"] += r.cost_amount
        d["orders"] += 1
    freshness = await _actual_data_at(session)
    return {
        "revenue": revenue,
        "cost": cost,
        "gross_margin": revenue - cost,
        "gross_margin_percent": (revenue - cost) / revenue * 100 if revenue else None,
        "orders_completed": len(completed),
        "orders_confirmed": len(confirmed),
        "average_order_value": confirmed_sum / len(confirmed) if confirmed else None,
        "currency": "RUB",
        "by_day": [{"date_key": k, **v} for k, v in sorted(by_day.items())],
        **freshness,
    }


@api_router.get("/reports/kpi")
async def report_kpi(request: Request, session: AsyncSession = Depends(get_db),
                     principal: Principal = Depends(get_principal)):
    """All 8 KPI from chapter 3. N/A is returned (null + reason) when data is missing."""
    principal.require(ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_MANAGER)
    now = datetime.now(timezone.utc)
    # KPI-01 conversion: confirmed orders / requests * 100
    requests_count = (await session.execute(select(func.count()).select_from(FactRequest))).scalar_one()
    confirmed_orders = (await session.execute(select(func.count()).select_from(FactOrder))).scalar_one()
    kpi01 = confirmed_orders / requests_count * 100 if requests_count else None
    # KPI-02 average order value: sum confirmed orders / count
    confirmed_sum = (await session.execute(select(func.coalesce(func.sum(FactOrder.order_amount), 0)))).scalar_one()
    kpi02 = confirmed_sum / confirmed_orders if confirmed_orders else None
    # KPI-03 gross margin: (revenue - cost) / revenue * 100
    revenue = (await session.execute(
        select(func.coalesce(func.sum(FactOrder.order_amount), 0)).where(FactOrder.status == "COMPLETED")
    )).scalar_one()
    cost = (await session.execute(
        select(func.coalesce(func.sum(FactOrder.cost_amount), 0)).where(FactOrder.status == "COMPLETED")
    )).scalar_one()
    kpi03 = (revenue - cost) / revenue * 100 if revenue else None
    # KPI-04 inventory turnover: cost of goods sold / average stock value (avg of first/last stock value)
    cogs = (await session.execute(select(func.coalesce(func.sum(FactOrderItem.cost_amount), 0)))).scalar_one()
    stock_rows = (await session.execute(select(FactStockSnapshot).order_by(FactStockSnapshot.occurred_at))).scalars().all()
    avg_stock_value = None
    if len(stock_rows) >= 2:
        # stock value proxy: unit cost is not in the event, use available * 0 -> N/A unless costs known
        avg_stock_value = None
    kpi04 = cogs / avg_stock_value if (cogs and avg_stock_value) else None
    # KPI-05 average assembly time (minutes) = mean(completed_at - started_at)
    durations = [r.duration_minutes for r in (await session.execute(select(FactAssembly))).scalars().all()
                 if r.duration_minutes is not None]
    kpi05 = sum(durations) / len(durations) if durations else None
    # KPI-06 share of successful tests
    tested = (await session.execute(
        select(func.count()).select_from(FactAssembly).where(FactAssembly.completed_at.is_not(None))
    )).scalar_one()
    passed = (await session.execute(
        select(func.count()).select_from(FactAssembly).where(FactAssembly.test_passed_flag.is_(True))
    )).scalar_one()
    kpi06 = passed / tested * 100 if tested else None
    # KPI-07 on-time completion
    issued = (await session.execute(
        select(func.count()).select_from(FactOrder).where(FactOrder.issued_at.is_not(None))
    )).scalar_one()
    on_time = (await session.execute(
        select(func.count()).select_from(FactOrder)
        .where(FactOrder.issued_at.is_not(None), FactOrder.promised_at.is_not(None),
               FactOrder.issued_at <= FactOrder.promised_at)
    )).scalar_one()
    kpi07 = on_time / issued * 100 if issued else None
    # KPI-08 share of shortage positions: requests where available < requested at check time
    snapshots = (await session.execute(select(FactStockSnapshot))).scalars().all()
    total_pos = len(snapshots)
    shortages = sum(1 for s in snapshots if s.available <= 0)
    kpi08 = shortages / total_pos * 100 if total_pos else None
    reasons = {
        "KPI-01": None if kpi01 is not None else "РќРµС‚ Р·Р°СЏРІРѕРє (Р·РЅР°РјРµРЅР°С‚РµР»СЊ = 0)",
        "KPI-02": None if kpi02 is not None else "РќРµС‚ РїРѕРґС‚РІРµСЂР¶РґС‘РЅРЅС‹С… Р·Р°РєР°Р·РѕРІ",
        "KPI-03": None if kpi03 is not None else "РќРµС‚ Р·Р°РІРµСЂС€С‘РЅРЅС‹С… СЃРґРµР»РѕРє РёР»Рё РѕС‚СЃСѓС‚СЃС‚РІСѓРµС‚ СЃРµР±РµСЃС‚РѕРёРјРѕСЃС‚СЊ",
        "KPI-04": None if kpi04 is not None else "РќРµРґРѕСЃС‚Р°С‚РѕС‡РЅРѕ РґР°РЅРЅС‹С… Рѕ СЃС‚РѕРёРјРѕСЃС‚Рё Р·Р°РїР°СЃРѕРІ РЅР° РЅР°С‡Р°Р»Рѕ/РєРѕРЅРµС† РїРµСЂРёРѕРґР°",
        "KPI-05": None if kpi05 is not None else "РќРµС‚ Р·Р°РІРµСЂС€С‘РЅРЅС‹С… Р·Р°РґР°РЅРёР№ СЃР±РѕСЂРєРё",
        "KPI-06": None if kpi06 is not None else "РќРµС‚ Р·Р°РІРµСЂС€С‘РЅРЅС‹С… С‚РµСЃС‚РёСЂРѕРІР°РЅРёР№",
        "KPI-07": None if kpi07 is not None else "РќРµС‚ РІС‹РґР°РЅРЅС‹С… Р·Р°РєР°Р·РѕРІ РёР»Рё РЅРµ Р·Р°С„РёРєСЃРёСЂРѕРІР°РЅ promised_at",
        "KPI-08": None if kpi08 is not None else "РќРµС‚ РґР°РЅРЅС‹С… РѕР± РѕСЃС‚Р°С‚РєР°С…",
    }
    return {
        "calculated_at": now.isoformat(),
        "kpi": {
            "KPI-01_conversion_percent": kpi01,
            "KPI-02_average_order_value": kpi02,
            "KPI-03_gross_margin_percent": kpi03,
            "KPI-04_inventory_turnover": kpi04,
            "KPI-05_avg_assembly_minutes": kpi05,
            "KPI-06_test_success_percent": kpi06,
            "KPI-07_on_time_percent": kpi07,
            "KPI-08_shortage_percent": kpi08,
        },
        "na_reasons": {k: v for k, v in reasons.items() if v},
        **(await _actual_data_at(session)),
    }


@api_router.get("/reports/stock")
async def report_stock(request: Request, session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPPLY)
    rows = (await session.execute(
        select(FactStockSnapshot).order_by(FactStockSnapshot.occurred_at)
    )).scalars().all()
    latest: dict[str, FactStockSnapshot] = {}
    for r in rows:
        latest[r.part_id] = r
    products = {str(p.id): p for p in (await session.execute(select(DimProduct))).scalars().all()}
    # FactStockSnapshot has part_id (not product_key); match the current DimProduct by part_id.
    product_by_part = {str(p.part_id): p for p in products.values()}
    items = []
    for s in latest.values():
        prod = product_by_part.get(str(s.part_id))
        items.append({
            "part_id": s.part_id,
            "sku": prod.sku if prod else "",
            "name": prod.name if prod else "",
            "on_hand": s.on_hand, "reserved": s.reserved, "available": s.available,
            "occurred_at": s.occurred_at.isoformat(),
        })
    return {"items": items, **(await _actual_data_at(session))}


@api_router.get("/reports/demand")
async def report_demand(request: Request, session: AsyncSession = Depends(get_db),
                        principal: Principal = Depends(get_principal)):
    """Demand by category / most requested items."""
    principal.require(ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_MANAGER)
    rows = (await session.execute(
        select(FactOrderItem.category, func.count(FactOrderItem.id).label("positions"),
               func.coalesce(func.sum(FactOrderItem.quantity), 0).label("qty"),
               func.coalesce(func.sum(FactOrderItem.revenue_amount), 0).label("revenue"))
        .group_by(FactOrderItem.category).order_by(func.sum(FactOrderItem.quantity).desc())
    )).all()
    request_rows = (await session.execute(
        select(FactRequest.purpose, func.count(FactRequest.id)).group_by(FactRequest.purpose)
        .order_by(func.count(FactRequest.id).desc()).limit(10)
    )).all()
    return {
        "by_category": [{"category": r[0], "positions": r[1], "qty": int(r[2]), "revenue": int(r[3])} for r in rows],
        "top_purposes": [{"purpose": r[0], "count": r[1]} for r in request_rows],
        **(await _actual_data_at(session)),
    }


@api_router.get("/reports/assembly")
async def report_assembly(request: Request, session: AsyncSession = Depends(get_db),
                          principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_MANAGER, ROLE_ENGINEER)
    rows = (await session.execute(select(FactAssembly))).scalars().all()
    durations = [r.duration_minutes for r in rows if r.duration_minutes is not None]
    tested = [r for r in rows if r.completed_at is not None]
    passed = [r for r in tested if r.test_passed_flag]
    return {
        "jobs_total": len({r.job_id for r in rows}),
        "tested_jobs": len({r.job_id for r in tested}),
        "passed_jobs": len({r.job_id for r in passed}),
        "avg_duration_minutes": sum(durations) / len(durations) if durations else None,
        "test_success_percent": len(passed) / len(tested) * 100 if tested else None,
        **(await _actual_data_at(session)),
    }


@api_router.get("/reports/audit-summary")
async def report_audit_summary(request: Request, session: AsyncSession = Depends(get_db),
                               principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT)
    return await _actual_data_at(session)


# --------------------------- Quality / reconciliation ------------------------

@api_router.get("/etl/status")
async def etl_status(request: Request, session: AsyncSession = Depends(get_db),
                     principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT, ROLE_MANAGER)
    runs = (await session.execute(select(ETLRun).order_by(ETLRun.id.desc()).limit(10))).scalars().all()
    q_count = (await session.execute(
        select(func.count()).select_from(QuarantineEvent).where(QuarantineEvent.resolved.is_(False))
    )).scalar_one()
    rec_errors = (await session.execute(
        select(func.count()).select_from(FactOrder).where(FactOrder.reconciliation_error.is_(True))
    )).scalar_one()
    dup = sum(r.events_duplicated for r in runs)
    return {
        "runs": [
            {"id": r.id, "started_at": r.started_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None,
             "events_received": r.events_received, "events_loaded": r.events_loaded,
             "events_duplicated": r.events_duplicated, "events_quarantined": r.events_quarantined,
             "reconciliation_errors": r.reconciliation_errors, "max_lag_seconds": r.max_lag_seconds,
             "status": r.status}
            for r in runs
        ],
        "quarantine_open": q_count,
        "reconciliation_errors": rec_errors,
        "duplicate_events": dup,
        **(await _actual_data_at(session)),
    }


@api_router.get("/etl/quarantine")
async def list_quarantine(request: Request, session: AsyncSession = Depends(get_db),
                          principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT)
    rows = (await session.execute(select(QuarantineEvent).order_by(QuarantineEvent.received_at.desc()).limit(200))).scalars().all()
    return [
        {"id": q.id, "event_id": q.event_id, "event_type": q.event_type, "error_code": q.error_code,
         "error_message": q.error_message, "received_at": q.received_at.isoformat(), "resolved": q.resolved}
        for q in rows
    ]


@api_router.post("/etl/reconcile")
async def reconcile(request: Request, session: AsyncSession = Depends(get_db),
                    principal: Principal = Depends(get_principal)):
    """Cross-check: sum of order facts in analytics vs. deals from AC-05 API."""
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT, ROLE_MANAGER)
    settings = request.app.state.settings
    client = request.app.state.ias.client
    total_facts = (await session.execute(select(func.coalesce(func.sum(FactOrder.order_amount), 0)))).scalar_one()
    completed_facts = (await session.execute(
        select(func.coalesce(func.sum(FactOrder.order_amount), 0)).where(FactOrder.status == "COMPLETED")
    )).scalar_one()
    resp = await client.get(settings.orders_url, "/api/v1/deals")
    deals_total = None
    if resp.status_code == 200:
        deals_total = sum(int(d.get("amount", 0)) for d in resp.json())
    diff = (completed_facts - deals_total) if deals_total is not None else None
    result = {
        "fact_completed_orders_revenue": completed_facts,
        "fact_confirmed_orders_revenue": total_facts,
        "deals_revenue": deals_total,
        "difference": diff,
        "ok": diff == 0 if diff is not None else None,
    }
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="etl.reconcile", resource_type="analytics", resource_id="reconcile",
                 correlation_id=request.state.correlation_id, details=result)
    return result


@api_router.post("/etl/replay")
async def replay(request: Request, session: AsyncSession = Depends(get_db),
                 principal: Principal = Depends(get_principal)):
    """Re-apply stored events to rebuild projections idempotently (all event_ids already applied are skipped)."""
    principal.require(ROLE_ADMIN)
    rows = (await session.execute(select(OutboxEvent).order_by(OutboxEvent.occurred_at))).scalars().all()
    reloaded = 0
    for ev in rows:
        envelope = {
            "event_id": ev.event_id, "type": ev.event_type, "aggregate_id": ev.aggregate_id,
            "version": ev.version, "occurred_at": ev.occurred_at.isoformat(),
            "schema_version": ev.schema_version, "producer": ev.producer,
            "correlation_id": ev.correlation_id, "payload": ev.payload,
        }
        # delete then re-apply to check idempotency of the projection (facts are keyed by event_id)
        res = await etl.apply_event(session, envelope)
        if res == "duplicate":
            reloaded += 0  # skip
        else:
            reloaded += 1
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="etl.replay", resource_type="analytics", resource_id="replay",
                 correlation_id=request.state.correlation_id, details={"events": len(rows), "reloaded": reloaded})
    return {"events": len(rows), "applied": reloaded}

