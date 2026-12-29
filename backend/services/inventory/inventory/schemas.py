from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class StockOut(BaseModel):
    part_id: str
    warehouse_id: str
    on_hand: int
    reserved: int
    available: int
    version: int


class SupplyItemIn(BaseModel):
    part_id: str
    qty: int = Field(gt=0)
    unit_cost: int = Field(ge=0)


class SupplyCreate(BaseModel):
    supplier_id: str
    supplier_name: str = ""
    document_no: str = ""
    note: str = ""
    items: list[SupplyItemIn] = Field(min_length=1)


class SupplyItemOut(BaseModel):
    part_id: str
    qty: int
    unit_cost: int


class SupplyOut(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    document_no: str
    received_at: datetime
    note: str
    items: list[SupplyItemOut]


class ReservationItemIn(BaseModel):
    part_id: str
    qty: int = Field(gt=0)


class ReservationCreate(BaseModel):
    order_id: str
    items: list[ReservationItemIn] = Field(min_length=1)
    ttl_minutes: int = Field(default=60, ge=1, le=10080)
    correlation_id: str | None = None


class ReservationItemOut(BaseModel):
    part_id: str
    qty: int


class ReservationOut(BaseModel):
    reservation_id: str
    order_id: str
    status: str
    items: list[ReservationItemOut]
    expires_at: datetime | None = None
    created_at: datetime | None = None
