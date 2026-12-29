"""AC-09 Аудит: приём событий аудита, журнал (append-only), просмотр."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, UUIDPrimaryKeyMixin, utcnow, TZDateTime

SpecType = JSON().with_variant(JSONB(), "postgresql")


class AuditRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_records"
    __table_args__ = (UniqueConstraint("event_id", name="uq_audit_event_id"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False, default="anonymous", index=True)
    actor_roles: Mapped[list[str]] = mapped_column(SpecType, nullable=False, default=list)
    service: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, default="success")
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    received_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
