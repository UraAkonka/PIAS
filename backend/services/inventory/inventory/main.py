"""AC-02 Склад и снабжение service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings

from .api import api_router, internal_router


class Settings(BaseServiceSettings):
    service_name: str = "inventory"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="inventory",
        title="AC-02 Склад и снабжение",
        api_routers=[api_router],
        internal_routers=[internal_router],
    )
