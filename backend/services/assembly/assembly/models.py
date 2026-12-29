"""AC-06 Сборка: задания сборки, этапы, тесты, результат (A3.3–A3.5)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow, TZDateTime

SpecType = JSON().with_variant(JSONB(), "postgresql")


class AssemblyJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "assembly_jobs"
    __table_args__ = (UniqueConstraint("order_id", name="uq_assembly_job_order"),)

    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_number: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    # PENDING | IN_PROGRESS | TESTING | DONE | FAILED
    items: Mapped[list[dict[str, Any]]] = mapped_column(SpecType, nullable=False, default=list)
    engineer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    testing_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    last_test_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    test_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class TestProtocol(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "test_protocols"

    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tests: Mapped[list[dict[str, Any]]] = mapped_column(SpecType, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tested_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tested_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
