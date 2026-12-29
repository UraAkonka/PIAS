"""AC-05 Заказы и сделки: жизненный цикл, оркестрация резерва, снимок цены."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow, TZDateTime

SpecType = JSON().with_variant(JSONB(), "postgresql")

ORDER_STATUSES = {
    "NEW", "RESERVING", "CONFIRMED", "IN_ASSEMBLY", "READY",
    "COMPLETING", "COMPLETED", "CANCELLED",
}


class Order(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_order_idempotency_key"),)

    number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    configuration_id: Mapped[str] = mapped_column(String(36), nullable=False)
    configuration_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW", index=True)
    # server-side price snapshot (the client never sends a trusted price)
    price_snapshot: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    reservation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    manager_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    required_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class OrderItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "order_items"

    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    part_id: Mapped[str] = mapped_column(String(36), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    price: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cost: Mapped[int | None] = mapped_column(Integer, nullable=True)  # unit_cost_snapshot (KPI-03)


class Deal(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "deals"
    __table_args__ = (UniqueConstraint("order_id", name="uq_deal_order"),)

    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RUB")
    completed_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
