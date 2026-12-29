"""Transactional outbox and inbox (ADR-004).

- Outbox: the service writes business state and the event row in ONE DB
  transaction; the relay publishes later with publisher confirms and only then
  marks the row `published`. Delivery is at-least-once (never exactly-once).
- Inbox: a consumer records event_id together with its state change in one
  transaction; duplicates are skipped, a version gap is reported for
  reconciliation.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, new_uuid, TZDateTime
from .db import utcnow  # re-exported for services


class OutboxMessage(Base):
    __tablename__ = "outbox_messages"
    __table_args__ = (UniqueConstraint("event_id", name="uq_outbox_event_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(new_uuid()))
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    aggregate_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)  # JSON envelope
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class InboxMessage(Base):
    __tablename__ = "inbox_messages"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    consumer: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)


class ConsumerOffset(Base):
    """Last applied aggregate version per stream, to detect version gaps."""

    __tablename__ = "consumer_offsets"

    consumer: Mapped[str] = mapped_column(String(64), primary_key=True)
    stream: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)


def add_outbox(
    session: AsyncSession,
    *,
    event_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
    producer: str,
    aggregate_version: int = 1,
    correlation_id: str | None = None,
    event_id: str | None = None,
) -> OutboxMessage:
    from .events import envelope  # local import to avoid cycles

    env = envelope(
        event_type,
        aggregate_id,
        payload,
        producer=producer,
        version=aggregate_version,
        correlation_id=correlation_id,
        event_id=event_id,
    )
    msg = OutboxMessage(
        event_id=env.event_id,
        event_type=event_type,
        aggregate_id=str(aggregate_id),
        aggregate_version=aggregate_version,
        payload=env.model_dump_json(),
        correlation_id=correlation_id,
    )
    session.add(msg)
    return msg


async def claim_outbox_batch(session: AsyncSession, limit: int = 100) -> list[OutboxMessage]:
    stmt = (
        select(OutboxMessage)
        .where(OutboxMessage.published_at.is_(None))
        .order_by(OutboxMessage.created_at)
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


async def mark_outbox_published(session: AsyncSession, msg_id: str) -> None:
    await session.execute(
        update(OutboxMessage)
        .where(OutboxMessage.id == msg_id)
        .values(published_at=datetime.now(timezone.utc), last_error=None)
    )


async def mark_outbox_failed(session: AsyncSession, msg_id: str, error: str) -> None:
    await session.execute(
        update(OutboxMessage)
        .where(OutboxMessage.id == msg_id)
        .values(
            attempts=OutboxMessage.attempts + 1,
            last_error=error[:2000],
        )
    )


async def is_duplicate(session: AsyncSession, event_id: str) -> bool:
    row = await session.get(InboxMessage, event_id)
    return row is not None


async def record_inbox(
    session: AsyncSession,
    *,
    event_id: str,
    event_type: str,
    aggregate_id: str,
    aggregate_version: int,
    consumer: str,
) -> bool:
    """Record an event. Returns False if it was already processed (duplicate)."""
    existing = await session.get(InboxMessage, event_id)
    if existing is not None:
        return False
    session.add(
        InboxMessage(
            event_id=event_id,
            event_type=event_type,
            aggregate_id=aggregate_id,
            aggregate_version=aggregate_version,
            consumer=consumer,
        )
    )
    return True


async def apply_offset(
    session: AsyncSession, *, consumer: str, stream: str, version: int
) -> tuple[bool, bool]:
    """Update the consumer offset.

    Returns (is_stale, has_gap). is_stale=True means an older version arrived;
    has_gap=True means a version was skipped (reconciliation needed).
    """
    row = await session.get(ConsumerOffset, (consumer, stream))
    if row is None:
        session.add(ConsumerOffset(consumer=consumer, stream=stream, last_version=version))
        return False, False
    if version <= row.last_version:
        return True, False
    gap = version - row.last_version > 1
    row.last_version = version
    row.updated_at = datetime.now(timezone.utc)
    return False, gap


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
