"""Audit publishing helper (AC-09).

Significant actions are recorded through the AuditEvent topic. The audit service
is the only writer of the audit journal; other services only publish events.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .events import EVENT_AUDIT_EVENT
from .outbox import add_outbox


def audit_action(
    session: AsyncSession,
    *,
    service: str,
    actor_id: str | None,
    actor_roles: list[str] | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    outcome: str = "success",
    correlation_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an AuditEvent to the current transaction's outbox (atomic with the action)."""
    payload = {
        "actor_id": actor_id or "anonymous",
        "actor_roles": actor_roles or [],
        "service": service,
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id) if resource_id is not None else None,
        "outcome": outcome,
        "correlation_id": correlation_id,
        "details": details or {},
    }
    add_outbox(
        session,
        event_type=EVENT_AUDIT_EVENT,
        aggregate_id=str(resource_id or actor_id or "system"),
        payload=payload,
        producer=service,
        aggregate_version=1,
        correlation_id=correlation_id,
    )
