"""AC-06 Сборка service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings
from ias_common.events import EVENT_ORDER_CANCELLED, EVENT_ORDER_CONFIRMED

from .api import api_router, handle_order_cancelled, handle_order_confirmed


class Settings(BaseServiceSettings):
    service_name: str = "assembly"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="assembly",
        title="AC-06 Сборка",
        api_routers=[api_router],
        consumers={EVENT_ORDER_CONFIRMED: handle_order_confirmed, EVENT_ORDER_CANCELLED: handle_order_cancelled},
    )
