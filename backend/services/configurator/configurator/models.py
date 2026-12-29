"""AC-04 Конфигуратор: версионируемые спецификации ПК и проверка совместимости."""
from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

SpecType = JSON().with_variant(JSONB(), "postgresql")


class Configuration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "configurations"
    __table_args__ = (UniqueConstraint("request_id", "version", name="uq_config_request_version"),)

    request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    # DRAFT | APPROVED | ORDERED | REJECTED
    items: Mapped[list[dict[str, Any]]] = mapped_column(SpecType, nullable=False, default=list)
    # [{part_id, sku, name, category, qty, price, price_version, specs}]
    total_price: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    rules_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    compatibility: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
