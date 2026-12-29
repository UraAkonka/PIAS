from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ConfigItemIn(BaseModel):
    part_id: str
    qty: int = Field(default=1, ge=1, le=100)


class ConfigurationCreate(BaseModel):
    request_id: str
    items: list[ConfigItemIn] = Field(min_length=1)
    notes: str = ""


class ConfigItemOut(BaseModel):
    part_id: str
    sku: str
    name: str
    category: str
    qty: int
    price: int
    price_version: int
    specs: dict


class ConfigurationOut(BaseModel):
    configuration_id: str
    request_id: str
    version: int
    status: str
    items: list[ConfigItemOut]
    total_price: int
    currency: str
    rules_version: int
    compatibility: dict
    notes: str
    created_at: datetime | None = None
    order_id: str | None = None
    order_number: str | None = None


class CompatibilityCheckIn(BaseModel):
    items: list[ConfigItemIn] = Field(min_length=1)
