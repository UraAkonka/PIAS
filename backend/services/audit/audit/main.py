"""AC-09 Аудит service entry point."""
from __future__ import annotations

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings
from ias_common.events import EVENT_AUDIT_EVENT

from .api import api_router, handle_audit_event


class Settings(BaseServiceSettings):
    service_name: str = "audit"


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="audit",
        title="AC-09 Аудит",
        api_routers=[api_router],
        consumers={EVENT_AUDIT_EVENT: handle_audit_event},
    )
