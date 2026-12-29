from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class CustomerCreate(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    consent_reference: str = ""
    owner_subject: str | None = None  # manager may create a profile for a client


class CustomerOut(BaseModel):
    id: str
    owner_subject: str
    full_name: str
    email: str
    phone: str
    consent_reference: str
    is_active: bool


class RequestCreate(BaseModel):
    customer_id: str | None = None
    budget: int = Field(ge=0, description="Budget in kopecks")
    purpose: str = ""
    preferences: dict = Field(default_factory=dict)
    comment: str = ""


class RequestOut(BaseModel):
    id: str
    customer_id: str
    budget: int
    purpose: str
    preferences: dict
    status: str
    comment: str
    created_at: datetime
    created_by: str | None = None


class RequestStatusUpdate(BaseModel):
    status: str
    comment: str | None = None


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    full_name: str = ""
    email: str = ""
    phone: str = ""
    consent: bool = True


class LoginIn(BaseModel):
    username: str
    password: str


class AuthUserOut(BaseModel):
    user_id: str
    username: str
    full_name: str
    email: str
    phone: str
    role: str


class LoginOut(BaseModel):
    token: str
    user: AuthUserOut
