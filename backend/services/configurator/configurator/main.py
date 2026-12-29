"""AC-04 Конфигуратор service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings

from .api import api_router


class Settings(BaseServiceSettings):
    service_name: str = "configurator"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="configurator",
        title="AC-04 Конфигуратор",
        api_routers=[api_router],
    )
