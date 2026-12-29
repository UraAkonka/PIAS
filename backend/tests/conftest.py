"""Pytest fixtures: spin up each service against an isolated SQLite DB with auth disabled.

The services read DATABASE_URL from the environment; conftest points them to a
temporary SQLite file so that unit/integration tests do not need Docker.
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in [ROOT / "common", *sorted((ROOT / "services").glob("*"))]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


@pytest.fixture()
def sqlite_url(tmp_path):
    db = tmp_path / f"test_{uuid.uuid4().hex}.db"
    return f"sqlite+aiosqlite:///{db.as_posix()}"


@pytest.fixture()
def make_app(sqlite_url, monkeypatch):
    """Factory: create a service app backed by a fresh SQLite database."""
    monkeypatch.setenv("DATABASE_URL", sqlite_url)
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("ENABLE_OUTBOX_RELAY", "false")
    monkeypatch.setenv("ENABLE_CONSUMERS", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "true")

    from ias_common.config import BaseServiceSettings
    from ias_common.db import Base
    from sqlalchemy.ext.asyncio import create_async_engine

    async def _create(module: str, *, seed: bool = True):
        import importlib

        mod = importlib.import_module(module)
        app = mod.create_app()
        engine = create_async_engine(sqlite_url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()
        return app

    return _create


@pytest.fixture()
def client_for(make_app):
    """Returns an async helper that creates an httpx AsyncClient for a service module."""
    import httpx

    async def _client(module: str, headers: dict | None = None):
        app = await make_app(module)
        transport = httpx.ASGITransport(app=app)
        client = httpx.AsyncClient(transport=transport, base_url="http://test",
                                   headers=headers or {"X-Debug-User": "tester", "X-Debug-Roles": "admin"})
        return app, client

    return _client
