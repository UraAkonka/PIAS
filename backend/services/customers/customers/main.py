"""AC-03 Клиенты service entry point."""
from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import select

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings

from .api import api_router

# Демо-пользователи для локального входа по логину/паролю (пароль = логин).
DEMO_USERS = [
    ("client1", "client", "Клиент Демо", "client1@example.test"),
    ("manager", "manager", "Менеджер Демо", "manager@example.test"),
    ("supply", "supply", "Снабжение Демо", "supply@example.test"),
    ("engineer", "engineer", "Инженер Демо", "engineer@example.test"),
    ("director", "management", "Руководитель Демо", "director@example.test"),
    ("admin", "admin", "Администратор Демо", "admin@example.test"),
]


class Settings(BaseServiceSettings):
    service_name: str = "customers"


async def seed_demo_users(svc) -> None:
    """Создаёт демо-пользователей (если включено SEED_DEMO_DATA и их ещё нет)."""
    if not getattr(svc.settings, "seed_demo_data", False):
        return
    from .api import _hash_password
    from .models import Customer, User

    async with svc.session_factory() as session:
        for username, role, full_name, email in DEMO_USERS:
            existing = (await session.execute(select(User).where(User.username == username))).scalar_one_or_none()
            if existing is None:
                session.add(User(username=username, password_hash=_hash_password(username),
                                 full_name=full_name, email=email, phone="", role=role, is_active=True))
            customer = (await session.execute(select(Customer).where(Customer.owner_subject == username))).scalar_one_or_none()
            if customer is None:
                session.add(Customer(owner_subject=username, full_name=full_name, email=email, phone=""))
        await session.commit()


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="customers",
        title="AC-03 Клиенты",
        api_routers=[api_router],
        on_startup=seed_demo_users,
    )
