from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class OrderCreate(BaseModel):
    """Contract from section 2.7: request_id, configuration_id, configuration_version."""
    request_id: str
    configuration_id: str
    configuration_version: int = Field(ge=1)
    manager_id: str | None = None
    required_at: datetime | None = None  # promised issue date (KPI-07)


class OrderItemOut(BaseModel):
    part_id: str
    sku: str
    name: str
    category: str
    qty: int
    price: int
    price_version: int
    cost: int | None = None


class OrderOut(BaseModel):
    order_id: str
    number: str
    customer_id: str
    request_id: str
    configuration_id: str
    configuration_version: int
    status: str
    currency: str
    reservation_id: str | None = None
    price_snapshot: dict
    items: list[OrderItemOut] = Field(default_factory=list)
    version: int
    created_at: datetime | None = None
    completed_at: datetime | None = None
    required_at: datetime | None = None
    last_error: str | None = None
    created_by: str | None = None
    manager_id: str | None = None


class DealOut(BaseModel):
    deal_id: str
    order_id: str
    amount: int
    currency: str
    completed_at: datetime
