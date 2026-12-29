"""AC-07 Аналитика service entry point: RabbitMQ consumer + ETL loader."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI

from ias_common.app import make_app
from ias_common.config import BaseServiceSettings
from ias_common.events import (
    EVENT_ASSEMBLY_COMPLETED, EVENT_ASSEMBLY_STARTED, EVENT_ORDER_COMPLETED,
    EVENT_ORDER_CONFIRMED, EVENT_REQUEST_CREATED, EVENT_STOCK_CHANGED,
)

from . import etl
from .api import api_router
from .graphql_api import graphql_router

logger = logging.getLogger("analytics.consumer")


class Settings(BaseServiceSettings):
    service_name: str = "analytics"


async def handle_event(settings, envelope: dict[str, Any]) -> None:
    """Consume one event: idempotent load into the star schema with ETL quality checks."""
    from ias_common.db_session import create_engine, create_session_factory

    from .models import ETLRun

    engine = create_engine(settings)
    factory = create_session_factory(engine)
    received_at = datetime.now(timezone.utc)
    try:
        async with factory() as s:
            run = ETLRun(started_at=received_at, status="RUNNING")
            s.add(run)
            await s.flush()
            try:
                result = await etl.apply_event(s, envelope)
                run.events_received += 1
                if result == "loaded":
                    run.events_loaded += 1
                elif result == "duplicate":
                    run.events_duplicated += 1
                else:
                    run.events_quarantined += 1
                occurred = envelope.get("occurred_at")
                if occurred:
                    try:
                        occ = datetime.fromisoformat(str(occurred).replace("Z", "+00:00"))
                        lag = max(0.0, (datetime.now(timezone.utc) - occ).total_seconds())
                        run.max_lag_seconds = int(lag)
                        if lag > 300:
                            logger.warning("ETL lag %.0fs for %s", lag, envelope.get("event_id"))
                    except ValueError:
                        pass
                run.finished_at = datetime.now(timezone.utc)
                run.status = "SUCCESS"
                await s.commit()
            except Exception as exc:  # noqa: BLE001
                await s.rollback()
                logger.exception("ETL failed for event %s: %s", envelope.get("event_id"), exc)
                raise
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    settings = Settings()
    return make_app(
        settings=settings,
        service_code="analytics",
        title="AC-07 Аналитика",
        api_routers=[api_router, graphql_router],
        consumers={
            EVENT_REQUEST_CREATED: handle_event,
            EVENT_STOCK_CHANGED: handle_event,
            EVENT_ORDER_CONFIRMED: handle_event,
            EVENT_ASSEMBLY_STARTED: handle_event,
            EVENT_ASSEMBLY_COMPLETED: handle_event,
            EVENT_ORDER_COMPLETED: handle_event,
        },
    )
