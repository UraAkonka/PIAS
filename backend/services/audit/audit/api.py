"""AC-09 РђСѓРґРёС‚ API: Р¶СѓСЂРЅР°Р» РґРµР№СЃС‚РІРёР№ (append-only), РїСЂРёС‘Рј AuditEvent-СЃРѕР±С‹С‚РёР№."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.auth import Principal, ROLE_ADMIN, ROLE_MANAGEMENT, get_principal
from ias_common.deps import get_db
from ias_common.errors import Forbidden

from .models import AuditRecord

logger = logging.getLogger("audit")
SERVICE = "audit"

api_router = APIRouter(tags=["audit"])





def _out(r: AuditRecord) -> dict[str, Any]:
    return {
        "record_id": str(r.id), "seq": r.seq, "event_id": r.event_id,
        "occurred_at": r.occurred_at.isoformat(), "received_at": r.received_at.isoformat(),
        "actor_id": r.actor_id, "actor_roles": r.actor_roles or [], "service": r.service,
        "action": r.action, "resource_type": r.resource_type, "resource_id": r.resource_id,
        "outcome": r.outcome, "correlation_id": r.correlation_id, "details": r.details or {},
    }


@api_router.get("/audit")
async def list_audit(
    actor_id: str | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    outcome: str | None = None,
    service: str | None = None,
    correlation_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    """Audit journal view. Available to admin and management (aggregated read-only)."""
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT)
    stmt = select(AuditRecord).order_by(AuditRecord.seq.desc())
    if actor_id:
        stmt = stmt.where(AuditRecord.actor_id == actor_id)
    if action:
        stmt = stmt.where(AuditRecord.action == action)
    if resource_type:
        stmt = stmt.where(AuditRecord.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditRecord.resource_id == resource_id)
    if outcome:
        stmt = stmt.where(AuditRecord.outcome == outcome)
    if service:
        stmt = stmt.where(AuditRecord.service == service)
    if correlation_id:
        stmt = stmt.where(AuditRecord.correlation_id == correlation_id)
    rows = (await session.execute(stmt.limit(limit).offset(offset))).scalars().all()
    total = (await session.execute(select(func.count()).select_from(AuditRecord))).scalar_one()
    return {"total": total, "items": [_out(r) for r in rows]}


@api_router.get("/audit/{record_id}")
async def get_audit_record(record_id: str, session: AsyncSession = Depends(get_db),
                           principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT)
    import uuid as _uuid

    try:
        rid = _uuid.UUID(record_id)
    except ValueError:
        from ias_common.errors import NotFound

        raise NotFound("AUDIT_NOT_FOUND", "Audit record not found")
    r = await session.get(AuditRecord, rid)
    if r is None:
        from ias_common.errors import NotFound

        raise NotFound("AUDIT_NOT_FOUND", "Audit record not found")
    return _out(r)


@api_router.get("/audit/summary/by-action")
async def summary_by_action(session: AsyncSession = Depends(get_db),
                            principal: Principal = Depends(get_principal)):
    principal.require(ROLE_ADMIN, ROLE_MANAGEMENT)
    rows = (await session.execute(
        select(AuditRecord.action, AuditRecord.outcome, func.count(AuditRecord.id))
        .group_by(AuditRecord.action, AuditRecord.outcome)
        .order_by(func.count(AuditRecord.id).desc())
    )).all()
    return [{"action": r[0], "outcome": r[1], "count": r[2]} for r in rows]


# ---------------------- Event consumer: AuditEvent ---------------------------

async def handle_audit_event(settings, envelope: dict[str, Any]) -> None:
    """AC-09 receives AuditEvent from AC-01вЂ¦AC-08 and stores it append-only, idempotently."""
    from ias_common.db_session import create_engine, create_session_factory

    from ias_common.events import EVENT_AUDIT_EVENT
    from ias_common.outbox import record_inbox

    payload = envelope.get("payload") or {}
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            try:
                # global inbox table (same in every service DB)
                from ias_common.outbox import InboxMessage

                if await s.get(InboxMessage, envelope["event_id"]) is not None:
                    await s.commit()
                    return
                s.add(InboxMessage(event_id=envelope["event_id"], event_type=envelope.get("type", EVENT_AUDIT_EVENT),
                                   aggregate_id=str(envelope.get("aggregate_id", "")),
                                   aggregate_version=int(envelope.get("version", 1)), consumer=SERVICE))
                next_seq = (await s.execute(select(func.coalesce(func.max(AuditRecord.seq), 0)))).scalar_one() + 1
                record = AuditRecord(
                    event_id=envelope["event_id"],
                    seq=next_seq,
                    occurred_at=_parse_dt(envelope.get("occurred_at")),
                    actor_id=str(payload.get("actor_id") or "anonymous"),
                    actor_roles=list(payload.get("actor_roles") or []),
                    service=str(payload.get("service") or envelope.get("producer") or ""),
                    action=str(payload.get("action") or "unknown"),
                    resource_type=str(payload.get("resource_type") or ""),
                    resource_id=(str(payload["resource_id"]) if payload.get("resource_id") is not None else None),
                    outcome=str(payload.get("outcome") or "success"),
                    correlation_id=payload.get("correlation_id") or envelope.get("correlation_id"),
                    details=payload.get("details") or {},
                )
                s.add(record)
                await s.commit()
            except Exception:
                await s.rollback()
                raise
    finally:
        await engine.dispose()


def _parse_dt(value: Any):
    from datetime import datetime, timezone

    if value is None:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)

