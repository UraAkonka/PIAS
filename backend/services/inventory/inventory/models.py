"""AC-02 Склад и снабжение: поставки, остатки, резервы, списания."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    cast,
    CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow, TZDateTime

SpecType = JSON().with_variant(JSONB(), "postgresql")


class Stock(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "stock"
    __table_args__ = (
        UniqueConstraint("part_id", "warehouse_id", name="uq_stock_part_warehouse"),
        CheckConstraint("on_hand >= reserved", name="on_hand_ge_reserved"),
        CheckConstraint("reserved >= 0", name="reserved_non_negative"),
    )

    part_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, default="main")
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Supply(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "supplies"

    supplier_id: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    document_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    received_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    items: Mapped[list["SupplyItem"]] = relationship(
        primaryjoin="cast(Supply.id, String) == foreign(SupplyItem.supply_id)",
        cascade="all, delete-orphan", lazy="selectin", viewonly=True,
    )


class SupplyItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "supply_items"

    supply_id: Mapped[str] = mapped_column(String(36),
                                           nullable=False, index=True)
    part_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[int] = mapped_column(Integer, nullable=False)



class Reservation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "reservations"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_reservation_idempotency_key"),)

    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    # ACTIVE | RELEASED | WRITTEN_OFF
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    written_off_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    items: Mapped[list["ReservationItem"]] = relationship(
        primaryjoin="cast(Reservation.id, String) == foreign(ReservationItem.reservation_id)",
        cascade="all, delete-orphan", lazy="selectin", viewonly=True,
    )


class ReservationItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "reservation_items"

    reservation_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)

    part_id: Mapped[str] = mapped_column(String(36), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    # No ORM relationship to Reservation: items are always loaded explicitly by
    # reservation_id, which keeps detached copies from triggering back-population.


class StockMovement(UUIDPrimaryKeyMixin, Base):
    """History of stock operations (receipt, reserve, release, write_off)."""

    __tablename__ = "stock_movements"

    part_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, default="main")
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # receipt|reserve|release|write_off
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    ref_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # reservation/supply id
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
