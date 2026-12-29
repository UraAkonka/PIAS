"""AC-05 Заказы и сделки service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings
from ias_common.events import EVENT_ASSEMBLY_COMPLETED, EVENT_ORDER_COMPENSATE

from .api import api_router, handle_assembly_completed, handle_compensation, internal_router


class Settings(BaseServiceSettings):
    service_name: str = "orders"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="orders",
        title="AC-05 Заказы и сделки",
        api_routers=[api_router],
        internal_routers=[internal_router],
        consumers={
            EVENT_ASSEMBLY_COMPLETED: handle_assembly_completed,
            EVENT_ORDER_COMPENSATE: handle_compensation,
        },
    )
