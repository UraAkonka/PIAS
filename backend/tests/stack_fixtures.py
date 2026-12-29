"""pytest stack fixture: all 8 services on isolated SQLite DBs with ASGI routing."""
from __future__ import annotations

import importlib
import json
import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio

from ias_common import clients as clients_mod
from ias_common.errors import DomainError


class ASGIInternalClient(clients_mod.InternalClient):
    """Routes internal service calls to in-process ASGI apps instead of the network."""

    routes: dict[str, Any] = {}

    async def request(self, method, base_url, path, *, json=None, params=None, headers=None,
                      idempotency_key=None, correlation_id=None, raise_on_status=False, **extra):
        app = self.routes.get(base_url.rstrip("/"))
        if app is None:
            raise DomainError("NO_ROUTE", f"No test route for {base_url}")
        call_headers = {
            "X-Internal-Token": self.settings.internal_token,
            "X-Service": self.settings.service_name,
        }
        if idempotency_key:
            call_headers["Idempotency-Key"] = idempotency_key
        if correlation_id:
            call_headers["X-Correlation-ID"] = correlation_id
        call_headers.update(headers or {})
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=base_url) as c:
            return await c.request(method, path, json=json, params=params, headers=call_headers)

def make_client(app, user="admin", roles="admin,manager,supply,engineer,management,client"):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"X-Debug-User": user, "X-Debug-Roles": roles},
    )


SERVICES = ["catalog", "inventory", "customers", "configurator", "orders", "assembly", "analytics", "audit"]
BASE_URLS = {
    "catalog": "http://catalog:8001", "inventory": "http://inventory:8002",
    "customers": "http://customers:8003", "configurator": "http://configurator:8004",
    "orders": "http://orders:8005", "assembly": "http://assembly:8006",
    "analytics": "http://analytics:8007", "audit": "http://audit:8008",
}


@pytest_asyncio.fixture()
async def stack(tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from ias_common.db import Base

    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("ENABLE_OUTBOX_RELAY", "false")
    monkeypatch.setenv("ENABLE_CONSUMERS", "false")
    monkeypatch.setenv("RABBITMQ_URL", "")
    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    monkeypatch.setenv("INTERNAL_TOKEN", "test-internal")

    urls = {n: f"sqlite+aiosqlite:///{(tmp_path / (n + '.db')).as_posix()}" for n in SERVICES}
    apps = {}
    for name in SERVICES:
        monkeypatch.setenv("DATABASE_URL", urls[name])
        mod = importlib.import_module(f"{name}.main")
        app = mod.create_app()
        app.state.settings.database_url = urls[name]
        app.state.settings.internal_token = "test-internal"
        app.state.ias.engine = create_async_engine(urls[name])
        app.state.ias.session_factory = async_sessionmaker(app.state.ias.engine, expire_on_commit=False)
        from ias_common.deps import set_session_factory

        set_session_factory(app.state.ias.session_factory)
        app.state.ias.client = ASGIInternalClient(app.state.settings)
        apps[name] = app
    ASGIInternalClient.routes = {BASE_URLS[n]: apps[n] for n in SERVICES}
    for n in SERVICES:
        eng = apps[n].state.ias.engine
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    seed = importlib.import_module("catalog.seed")
    async with apps["catalog"].state.ias.session_factory() as s:
        await seed.seed_compatibility_rules(s)
        await seed.seed_demo_components(s)
    clients = {n: make_client(apps[n]) for n in SERVICES}
    yield {"apps": apps, "clients": clients, "urls": urls}
    for c in clients.values():
        await c.aclose()
    for app in apps.values():
        await app.state.ias.engine.dispose()


async def seed_stock(stack, part_id: str, qty: int, cost: int = 1000):
    inv = stack["clients"]["inventory"]
    r = await inv.post("/api/v1/supplies", json={
        "supplier_id": "sup-1", "supplier_name": "Test supplier",
        "items": [{"part_id": part_id, "qty": qty, "unit_cost": cost}],
    })
    assert r.status_code == 201, r.text
    return r.json()


async def get_component_by_sku(stack, sku: str) -> dict:
    cat = stack["clients"]["catalog"]
    r = await cat.get("/api/v1/components", params={"search": sku, "limit": 500})
    assert r.status_code == 200
    for c in r.json():
        if c["sku"] == sku:
            return c
    raise AssertionError(f"component {sku} not found")


DEFAULT_SKUS = ["CPU-5600", "MB-B550M", "RAM-16-DDR4", "GPU-4060", "PSU-550", "CASE-MINI",
                "COOL-STOCK", "SSD-512"]


async def make_request(stack, budget: int = 10000000) -> str:
    r = await stack["clients"]["customers"].post("/api/v1/requests", json={
        "budget": budget, "purpose": "Р В Р’ВР В РЎвЂ“Р РЋР вЂљР В РЎвЂўР В Р вЂ Р В РЎвЂўР В РІвЂћвЂ“ Р В РЎСџР В РЎв„ў", "preferences": {"rgb": True},
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def full_flow(stack, skus: list[str] | None = None, stock_qty: int = 5):
    """Control scenario up to CONFIRMED order with a reservation."""
    skus = skus or DEFAULT_SKUS
    comps = [await get_component_by_sku(stack, s) for s in skus]
    for c in comps:
        await seed_stock(stack, c["id"], stock_qty, cost=1000)
    request_id = await make_request(stack)
    cfg = await stack["clients"]["configurator"].post("/api/v1/configurations", json={
        "request_id": request_id, "items": [{"part_id": c["id"], "qty": 1} for c in comps],
    })
    print("CFG", cfg.status_code, cfg.text[:500])
    assert cfg.status_code == 201, cfg.text
    configuration = cfg.json()
    r = await stack["clients"]["orders"].post("/api/v1/orders", json={
        "request_id": request_id, "configuration_id": configuration["configuration_id"],
        "configuration_version": configuration["version"],
    }, headers={"Idempotency-Key": str(uuid.uuid4())})
    print("ORDER", r.status_code, r.text[:800])
    assert r.status_code == 202, r.text
    order = r.json()
    assert order["status"] == "CONFIRMED", order
    return {"request_id": request_id, "configuration": configuration, "order": order,
            "components": comps, "skus": skus}


async def fetch_outbox(stack, service: str) -> list[dict]:
    from sqlalchemy import text

    eng = stack["apps"][service].state.ias.engine
    async with eng.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT event_type, payload, aggregate_id, aggregate_version, event_id FROM outbox_messages ORDER BY created_at"
        ))).all()
    return [{"event_type": r[0], "payload": json.loads(r[1]), "aggregate_id": r[2],
             "aggregate_version": r[3], "event_id": r[4]} for r in rows]



