from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class ComponentCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=40)
    brand: str = ""
    specs: dict = Field(default_factory=dict)
    price: int = Field(ge=0, description="Price in kopecks")
    description: str = ""

    @field_validator("category")
    @classmethod
    def lower_category(cls, v: str) -> str:
        return v.strip().lower()


class ComponentUpdate(BaseModel):
    name: str | None = None
    brand: str | None = None
    specs: dict | None = None
    description: str | None = None
    is_active: bool | None = None


class PriceUpdate(BaseModel):
    price: int = Field(ge=0, description="New price in kopecks")


class ComponentOut(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    brand: str
    specs: dict
    price: int
    price_version: int
    currency: str
    is_active: bool
    description: str
    model_config = {"from_attributes": True}


class RuleCreate(BaseModel):
    kind: str
    category_a: str
    category_b: str
    params: dict = Field(default_factory=dict)
    version: int = 1
    description: str = ""


class RuleOut(BaseModel):
    id: str
    kind: str
    category_a: str
    category_b: str
    params: dict
    version: int
    is_active: bool
    description: str
    model_config = {"from_attributes": True}
