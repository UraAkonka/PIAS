"""AC-03 Клиенты: профили клиентов и заявки (A2)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from ias_common.db import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow

SpecType = JSON().with_variant(JSONB(), "postgresql")


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "customers"

    # subject of the Keycloak account that owns the profile (object ownership, NFR-04)
    owner_subject: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    consent_reference: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Request(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "requests"

    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    budget: Mapped[int] = mapped_column(Integer, nullable=False)  # kopecks
    purpose: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    preferences: Mapped[dict[str, Any]] = mapped_column(SpecType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="NEW")
    # NEW | ORDERED | CANCELLED
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Зарегистрированный пользователь (клиент) для локальной авторизации.

    В production-профиле учётные записи ведёт Keycloak; в демо-режиме пользователь
    может зарегистрироваться сам — запись хранится здесь, пароль хранится как
    PBKDF2-HMAC-SHA256 хэш с солью (без открытого текста).
    """

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)

    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    full_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="client")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
