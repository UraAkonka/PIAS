"""Event envelope, topic names and canonical event types (section 2.3).

Envelope fields: event_id, aggregate_id, version, occurred_at, schema_version
plus type, producer, correlation_id and payload. Consumers apply idempotently
by event_id (inbox), verify aggregate versions and request reconciliation when
a version gap is detected.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1"

# Event types (section 2.3, table "Событие")
EVENT_REQUEST_CREATED = "RequestCreated"
EVENT_STOCK_CHANGED = "StockChanged"
EVENT_ORDER_CONFIRMED = "OrderConfirmed"
EVENT_ASSEMBLY_COMPLETED = "AssemblyCompleted"
EVENT_ORDER_COMPLETED = "OrderCompleted"
EVENT_ORDER_CANCELLED = "OrderCancelled"
EVENT_AUDIT_EVENT = "AuditEvent"
# Internal compensation commands routed through the same exchange
EVENT_ASSEMBLY_STARTED = "AssemblyStarted"
EVENT_ORDER_COMPENSATE = "OrderCompensationRequested"

# Routing keys are the event types themselves.
ROUTING_KEYS = {
    EVENT_REQUEST_CREATED,
    EVENT_STOCK_CHANGED,
    EVENT_ORDER_CONFIRMED,
    EVENT_ASSEMBLY_STARTED,
    EVENT_ASSEMBLY_COMPLETED,
    EVENT_ORDER_COMPLETED,
    EVENT_ORDER_CANCELLED,
    EVENT_AUDIT_EVENT,
    EVENT_ORDER_COMPENSATE,
}

QUEUE_CONSUMERS: dict[str, list[tuple[str, list[str]]]] = {
    # queue name (base) -> [(consumer service, routing keys)]
    "analytics.events": [("analytics", [
        EVENT_REQUEST_CREATED, EVENT_STOCK_CHANGED, EVENT_ORDER_CONFIRMED,
        EVENT_ASSEMBLY_STARTED, EVENT_ASSEMBLY_COMPLETED, EVENT_ORDER_COMPLETED,
    ])],
    "assembly.jobs": [("assembly", [EVENT_ORDER_CONFIRMED, EVENT_ORDER_COMPLETED, EVENT_ORDER_CANCELLED])],
    "orders.assembly": [("orders", [EVENT_ASSEMBLY_COMPLETED])],
    "audit.events": [("audit", [EVENT_AUDIT_EVENT])],
    "orders.compensation": [("orders", [EVENT_ORDER_COMPENSATE])],
}


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    type: str
    aggregate_id: str
    version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    schema_version: str = SCHEMA_VERSION
    producer: str = ""
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


def envelope(
    event_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
    *,
    producer: str,
    version: int = 1,
    correlation_id: str | None = None,
    event_id: str | None = None,
) -> EventEnvelope:
    return EventEnvelope(
        event_id=event_id or str(uuid4()),
        type=event_type,
        aggregate_id=str(aggregate_id),
        version=version,
        producer=producer,
        correlation_id=correlation_id,
        payload=payload,
    )
