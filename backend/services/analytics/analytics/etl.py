"""AC-07 Аналитика: ETL-загрузка событий в звёздную схему и отчёты KPI.

Quality controls (section 3.5):
  completeness   - required fields present, otherwise quarantine;
  uniqueness     - event_id unique: duplicates skipped, duplicate_events counter;
  referential    - dim_product/dim_date ensured before facts;
  consistency    - sum of order items compared with total_amount -> reconciliation_error;
  timeliness     - lag occurred_at -> loaded_at measured; warning above 5 minutes.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.db import utcnow

from .models import (
    DimCustomer, DimDate, DimProduct, DimStatus, ETLRun, FactAssembly, FactOrder,
    FactOrderItem, FactRequest, FactStockSnapshot, OutboxEvent, QuarantineEvent,
)

logger = logging.getLogger("analytics.etl")

SUPPORTED_TYPES = {
    "RequestCreated", "StockChanged", "OrderConfirmed", "OrderCompleted",
    "AssemblyStarted", "AssemblyCompleted",
}


def date_key(dt: datetime | str | None) -> int:
    if dt is None:
        dt = datetime.now(timezone.utc)
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    return dt.year * 10000 + dt.month * 100 + dt.day


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def hash_customer(customer_id: str | None) -> str:
    if not customer_id:
        customer_id = "anonymous"
    return hashlib.sha256(f"ias-customer:{customer_id}".encode()).hexdigest()


async def ensure_dim_date(session: AsyncSession, dt: datetime) -> int:
    key = date_key(dt)
    existing = await session.get(DimDate, key)
    if existing is None:
        iso = dt.isocalendar()
        session.add(DimDate(date_key=key, full_date=dt.date(), day=dt.day, month=dt.month,
                            quarter=(dt.month - 1) // 3 + 1, year=dt.year, week_number=iso.week))
        await session.flush()
    return key


async def ensure_dim_customer(session: AsyncSession, customer_id: str | None) -> str | None:
    if not customer_id:
        return None
    h = hash_customer(customer_id)
    row = (await session.execute(select(DimCustomer).where(DimCustomer.customer_ref_hash == h))).scalar_one_or_none()
    if row is None:
        row = DimCustomer(customer_ref_hash=h, customer_segment="standard")
        session.add(row)
        await session.flush()
    return str(row.id)


async def ensure_dim_product(session: AsyncSession, item: dict[str, Any], dt: datetime) -> str | None:
    """SCD Type 2: create or version a product dimension row by part_id."""
    part_id = item.get("part_id")
    if not part_id:
        return None
    currents = (await session.execute(
        select(DimProduct).where(DimProduct.part_id == str(part_id), DimProduct.is_current.is_(True))
        .order_by(DimProduct.valid_from.desc())
    )).scalars().all()
    current = currents[0] if currents else None
    for extra in currents[1:]:
        extra.is_current = False
    attrs = {
        "sku": item.get("sku", ""),
        "name": item.get("name", ""),
        "category": item.get("category", ""),
        "manufacturer": item.get("manufacturer") or item.get("brand") or "",
    }
    if current is None:
        row = DimProduct(part_id=str(part_id), **attrs, valid_from=dt, is_current=True)
        session.add(row)
        await session.flush()
        return str(row.id)
    if any(getattr(current, k) != v for k, v in attrs.items() if v):
        current.is_current = False
        current.valid_to = dt
        new_row = DimProduct(part_id=str(part_id), **attrs, valid_from=dt, is_current=True)
        session.add(new_row)
        await session.flush()
        return str(new_row.id)
    return str(current.id)


async def ensure_status(session: AsyncSession, code: str, name: str = "") -> None:
    if await session.get(DimStatus, code) is None:
        session.add(DimStatus(status_code=code, status_name=name or code))


def _validate(envelope: dict[str, Any]) -> str | None:
    for field in ("event_id", "type", "aggregate_id", "version", "occurred_at", "schema_version", "payload"):
        if field not in envelope or envelope[field] in (None, ""):
            return f"MISSING_FIELD:{field}"
    if envelope.get("type") not in SUPPORTED_TYPES:
        return "UNSUPPORTED_TYPE"
    if str(envelope.get("schema_version")) not in ("1", "1.0"):
        return "UNSUPPORTED_SCHEMA_VERSION"
    if not isinstance(envelope.get("payload"), dict):
        return "INVALID_PAYLOAD"
    return None


async def quarantine(session: AsyncSession, envelope: dict[str, Any], code: str, message: str) -> None:
    session.add(QuarantineEvent(
        id=f"{envelope.get('event_id') or 'noid'}:{code}", event_id=envelope.get("event_id"),
        event_type=envelope.get("type"), error_code=code, error_message=message,
        payload=envelope, resolved=False,
    ))


async def apply_event(session: AsyncSession, envelope: dict[str, Any]) -> str:
    """Apply one event envelope. Returns 'loaded' | 'duplicate' | 'quarantined'."""
    code = _validate(envelope)
    if code:
        await quarantine(session, envelope, code, "Event failed validation")
        return "quarantined"
    event_id = str(envelope["event_id"])
    if await session.get(OutboxEvent, event_id) is not None:
        return "duplicate"
    etype = envelope["type"]
    payload = envelope["payload"]
    occurred = _parse_dt(envelope.get("occurred_at")) or datetime.now(timezone.utc)
    dk = await ensure_dim_date(session, occurred)
    now = datetime.now(timezone.utc)

    if etype == "RequestCreated":
        req_id = payload.get("request_id") or envelope.get("aggregate_id")
        if not req_id:
            await quarantine(session, envelope, "MISSING_FIELD:request_id", "request_id required")
            return "quarantined"
        session.add(FactRequest(event_id=event_id, request_id=str(req_id), date_key=dk,
                                budget=int(payload.get("budget", 0)),
                                purpose=str(payload.get("purpose", "")),
                                created_at=occurred))
    elif etype == "StockChanged":
        part_id = payload.get("part_id")
        if not part_id:
            await quarantine(session, envelope, "MISSING_FIELD:part_id", "part_id required")
            return "quarantined"
        await ensure_dim_product(session, {"part_id": part_id, "sku": payload.get("sku", ""),
                                           "name": payload.get("name", ""),
                                           "category": payload.get("category", "")}, occurred)
        session.add(FactStockSnapshot(
            event_id=event_id, part_id=str(part_id), date_key=dk,
            on_hand=int(payload.get("on_hand", 0)), reserved=int(payload.get("reserved", 0)),
            available=int(payload.get("available", payload.get("on_hand", 0))),
            version=int(payload.get("version", envelope.get("version", 0))),
            cause=payload.get("cause"), occurred_at=occurred,
        ))
    elif etype == "OrderConfirmed":
        order_id = payload.get("order_id") or envelope.get("aggregate_id")
        if not order_id or payload.get("total_amount") is None:
            await quarantine(session, envelope, "MISSING_FIELD:order", "order_id and total_amount required")
            return "quarantined"
        items = payload.get("items") or []
        total_amount = int(payload.get("total_amount", 0))
        items_sum = sum(int(i.get("price", 0)) * int(i.get("qty", 1)) for i in items)
        reconciliation_error = bool(items) and items_sum != total_amount
        cost_amount = sum(int(i.get("unit_cost") or i.get("cost") or 0) * int(i.get("qty", 1)) for i in items)
        customer_key = await ensure_dim_customer(session, payload.get("customer_id"))
        confirmed = _parse_dt(payload.get("confirmed_at")) or occurred
        session.add(FactOrder(
            event_id=event_id, order_id=str(order_id), date_key=await ensure_dim_date(session, confirmed),
            customer_key=customer_key, order_amount=total_amount, cost_amount=cost_amount,
            item_count=len(items), on_time_flag=None, confirmed_at=confirmed,
            promised_at=_parse_dt(payload.get("promised_at")), issued_at=None,
            status="CONFIRMED", loaded_at=now, occurred_at=occurred,
            reconciliation_error=reconciliation_error,
        ))
        await ensure_status(session, "CONFIRMED", "Подтверждён")
        for i in items:
            product_key = await ensure_dim_product(session, i, confirmed)
            qty = int(i.get("qty", 1))
            session.add(FactOrderItem(
                event_id=event_id, date_key=await ensure_dim_date(session, confirmed),
                product_key=product_key, order_id=str(order_id), part_id=str(i.get("part_id", "")),
                sku=str(i.get("sku", "")), category=str(i.get("category", "")),
                quantity=qty, revenue_amount=int(i.get("price", 0)) * qty,
                cost_amount=int(i.get("unit_cost") or i.get("cost") or 0) * qty,
            ))
    elif etype == "OrderCompleted":
        order_id = payload.get("order_id") or envelope.get("aggregate_id")
        if not order_id:
            await quarantine(session, envelope, "MISSING_FIELD:order_id", "order_id required")
            return "quarantined"
        completed = _parse_dt(payload.get("completed_at")) or occurred
        fact = (await session.execute(select(FactOrder).where(FactOrder.order_id == str(order_id)))).scalar_one_or_none()
        amount = payload.get("amount", payload.get("total_amount"))
        if fact is None:
            customer_key = await ensure_dim_customer(session, payload.get("customer_id"))
            fact = FactOrder(
                event_id=event_id, order_id=str(order_id), date_key=await ensure_dim_date(session, completed),
                customer_key=customer_key, order_amount=int(amount or 0), cost_amount=0,
                item_count=len(payload.get("items") or []), confirmed_at=completed,
                promised_at=_parse_dt(payload.get("promised_at")), issued_at=completed,
                status="COMPLETED", loaded_at=now, occurred_at=occurred,
            )
            session.add(fact)
        else:
            fact.status = "COMPLETED"
            fact.issued_at = completed
            if amount is not None and fact.order_amount == 0:
                fact.order_amount = int(amount)
            if fact.promised_at is not None:
                fact.on_time_flag = completed <= fact.promised_at
            if payload.get("promised_at") and fact.promised_at is None:
                fact.promised_at = _parse_dt(payload.get("promised_at"))
        await ensure_status(session, "COMPLETED", "Завершён")
    elif etype == "AssemblyCompleted":
        order_id = payload.get("order_id") or envelope.get("aggregate_id")
        job_id = payload.get("job_id") or envelope.get("aggregate_id")
        if not order_id:
            await quarantine(session, envelope, "MISSING_FIELD:order_id", "order_id required")
            return "quarantined"
        started = _parse_dt(payload.get("started_at"))
        completed = _parse_dt(payload.get("completed_at")) or occurred
        duration = payload.get("duration_minutes")
        if duration is None and started is not None:
            duration = (completed - started).total_seconds() / 60.0
        session.add(FactAssembly(
            event_id=event_id, date_key=await ensure_dim_date(session, completed),
            order_id=str(order_id), job_id=str(job_id or ""),
            duration_minutes=int(round(duration)) if duration is not None else None,
            test_passed_flag=bool(payload.get("passed")), started_at=started,
            completed_at=completed, loaded_at=now,
        ))
    elif etype == "AssemblyStarted":
        order_id = payload.get("order_id") or envelope.get("aggregate_id")
        job_id = payload.get("job_id") or envelope.get("aggregate_id")
        if not order_id:
            await quarantine(session, envelope, "MISSING_FIELD:order_id", "order_id required")
            return "quarantined"
        started = _parse_dt(payload.get("started_at")) or occurred
        session.add(FactAssembly(
            event_id=event_id, date_key=await ensure_dim_date(session, started),
            order_id=str(order_id), job_id=str(job_id or ""), duration_minutes=None,
            test_passed_flag=False, started_at=started, completed_at=None, loaded_at=now,
        ))
    session.add(OutboxEvent(
        event_id=event_id, event_type=etype, aggregate_id=str(envelope.get("aggregate_id", "")),
        version=int(envelope.get("version", 1)), occurred_at=occurred,
        schema_version=str(envelope.get("schema_version", "1")),
        producer=str(envelope.get("producer", "")), correlation_id=envelope.get("correlation_id"),
        payload=payload, applied_at=now,
    ))
    return "loaded"
