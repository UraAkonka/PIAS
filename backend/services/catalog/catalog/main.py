"""AC-01 Catalog service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings

from .api import api_router, internal_router
from .seed import on_startup


class Settings(BaseServiceSettings):
    service_name: str = "catalog"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="catalog",
        title="AC-01 Каталог",
        api_routers=[api_router],
        internal_routers=[internal_router],
        on_startup=on_startup,
    )
