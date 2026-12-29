"""AC-07 Аналитика: звёздная схема (глава 3), KPI-01..KPI-08, контроль качества загрузки."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow, TZDateTime

SpecType = JSON().with_variant(JSONB(), "postgresql")


# ------------------------------- Dimensions ----------------------------------

class DimDate(Base):
    __tablename__ = "dim_date"

    date_key: Mapped[int] = mapped_column(Integer, primary_key=True)  # YYYYMMDD
    full_date: Mapped[date] = mapped_column(Date, nullable=False)
    day: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    quarter: Mapped[int] = mapped_column(Integer, nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    week_number: Mapped[int] = mapped_column(Integer, nullable=False)


class DimProduct(UUIDPrimaryKeyMixin, Base):
    """SCD Type 2: a new row is created when category/brand changes."""

    __tablename__ = "dim_product"

    part_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    manufacturer: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    valid_from: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class DimCustomer(UUIDPrimaryKeyMixin, Base):
    """Anonymous customer dimension: only a hash, no names/phones/emails."""

    __tablename__ = "dim_customer"
    __table_args__ = (UniqueConstraint("customer_ref_hash", name="uq_dim_customer_hash"),)

    customer_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_segment: Mapped[str] = mapped_column(String(40), nullable=False, default="standard")


class DimStatus(Base):
    __tablename__ = "dim_status"

    status_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    status_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")


# --------------------------------- Facts -------------------------------------

class FactOrder(UUIDPrimaryKeyMixin, Base):
    """One row per confirmed order (event_id unique -> idempotent load, T-06)."""

    __tablename__ = "fact_order"
    __table_args__ = (UniqueConstraint("event_id", name="uq_fact_order_event"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    date_key: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    order_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    on_time_flag: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    confirmed_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    promised_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="CONFIRMED")
    loaded_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    reconciliation_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class FactOrderItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "fact_order_item"
    __table_args__ = (UniqueConstraint("event_id", "order_id", "part_id", name="uq_fact_order_item"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    date_key: Mapped[int] = mapped_column(Integer, nullable=False)
    product_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    part_id: Mapped[str] = mapped_column(String(36), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revenue_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_amount: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class FactAssembly(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "fact_assembly"
    __table_args__ = (UniqueConstraint("event_id", name="uq_fact_assembly_event"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    date_key: Mapped[int] = mapped_column(Integer, nullable=False)
    product_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    duration_minutes: Mapped[float | None] = mapped_column(Integer, nullable=True)
    test_passed_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    started_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    loaded_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)


class FactRequest(UUIDPrimaryKeyMixin, Base):
    """Request funnel source for KPI-01/KPI-08 (RequestCreated)."""

    __tablename__ = "fact_request"
    __table_args__ = (UniqueConstraint("event_id", name="uq_fact_request_event"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    date_key: Mapped[int] = mapped_column(Integer, nullable=False)
    budget: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    purpose: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)


class FactStockSnapshot(UUIDPrimaryKeyMixin, Base):
    """StockChanged stream for KPI-04/KPI-08 (available qty history)."""

    __tablename__ = "fact_stock_snapshot"
    __table_args__ = (UniqueConstraint("event_id", name="uq_fact_stock_event"),)

    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    part_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    date_key: Mapped[int] = mapped_column(Integer, nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cause: Mapped[str | None] = mapped_column(String(32), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)


# --------------------------- Quality / observability --------------------------

class ETLRun(Base):
    __tablename__ = "etl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(TZDateTime(), nullable=True)
    events_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_loaded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_duplicated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_quarantined: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reconciliation_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_lag_seconds: Mapped[float] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="RUNNING")


class QuarantineEvent(Base):
    __tablename__ = "quarantine_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    event_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    received_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class OutboxEvent(Base):
    """Local copy of every applied event for replay / projection rebuild."""

    __tablename__ = "event_store"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    occurred_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(8), nullable=False, default="1")
    producer: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    applied_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, nullable=False)
