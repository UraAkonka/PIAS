"""AC-01 Каталог: компоненты, версии цен, правила совместимости."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow, TZDateTime

# JSONB on PostgreSQL, plain JSON on SQLite (local unit tests)
SpecType = JSON().with_variant(JSONB(), "postgresql")


class Component(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "components"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_component_sku"),
    )

    sku: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # cpu, motherboard, ...
    brand: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    specs: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    price: Mapped[int] = mapped_column(Integer, nullable=False)  # kopecks
    price_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class PriceHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "price_history"

    component_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    changed_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    changed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class CompatibilityRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned dictionary of compatibility rules (section 1.2.2).

    kind:
      requires_spec   - component A requires B with same value of spec key
      fits_spec       - list A fits B if B.specs[key] in A.specs[key+'s'] (or numeric compare)
      numeric_min     - numeric specs[a] >= numeric specs[b] * factor
    Rules not covered by the dictionary are escalated for manual review
    (AC-04 returns 422 COMPATIBILITY_UNKNOWN for unknown category pairs).
    """

    __tablename__ = "compatibility_rules"

    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    category_a: Mapped[str] = mapped_column(String(40), nullable=False)
    category_b: Mapped[str] = mapped_column(String(40), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
