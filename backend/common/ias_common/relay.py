"""Outbox relay: publishes pending rows with publisher confirms and marks them."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select, update

from .config import BaseServiceSettings
from .db_session import create_session_factory
from .messaging import Broker
from .outbox import OutboxMessage, mark_outbox_failed, mark_outbox_published

logger = logging.getLogger("ias.outbox_relay")


class OutboxRelay:
    def __init__(self, settings: BaseServiceSettings, session_factory, broker: Broker):
        self.settings = settings
        self.session_factory = session_factory
        self.broker = broker
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="outbox-relay")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.relay_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("outbox relay iteration failed: %s", exc)
            try:
                await asyncio.sleep(self.settings.outbox_poll_interval)
            except asyncio.CancelledError:
                raise

    async def relay_once(self) -> int:
        published = 0
        async with self.session_factory() as session:
            stmt = (
                select(OutboxMessage)
                .where(OutboxMessage.published_at.is_(None))
                .where(OutboxMessage.attempts < self.settings.outbox_max_attempts)
                .order_by(OutboxMessage.created_at)
                .with_for_update(skip_locked=True)
                .limit(self.settings.outbox_batch_size)
            )
            rows = (await session.execute(stmt)).scalars().all()
            for row in rows:
                try:
                    await self.broker.publish(row.event_type, row.payload, message_id=row.event_id)
                    row.published_at = datetime.now(timezone.utc)
                    row.last_error = None
                    published += 1
                except Exception as exc:  # noqa: BLE001
                    row.attempts += 1
                    row.last_error = str(exc)[:2000]
                await session.flush()
            await session.commit()
        return published

    async def outbox_backlog_seconds(self) -> float:
        async with self.session_factory() as session:
            row = (await session.execute(
                select(OutboxMessage.created_at)
                .where(OutboxMessage.published_at.is_(None))
                .order_by(OutboxMessage.created_at)
                .limit(1)
            )).scalar_one_or_none()
            if row is None:
                return 0.0
            return max(0.0, (datetime.now(timezone.utc) - row).total_seconds())
