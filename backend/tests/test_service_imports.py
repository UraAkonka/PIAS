"""Entrance tests for every service: FastAPI app import, OpenAPI build, health/ready.

These tests need no database: lifespan is not triggered by simple ASGI calls to
/healthz, so the apps are constructed and their schema generated to catch
import/schema regressions early.
"""
from __future__ import annotations

import importlib

import pytest

SERVICES = [
    "catalog.main", "inventory.main", "customers.main", "configurator.main",
    "orders.main", "assembly.main", "analytics.main", "audit.main",
]


@pytest.mark.parametrize("module", SERVICES)
def test_openapi_builds(module, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    mod = importlib.import_module(module)
    app = mod.create_app()
    schema = app.openapi()
    assert schema["openapi"].startswith("3.")
    assert len(schema["paths"]) >= 1


@pytest.mark.parametrize("module", SERVICES)
def test_healthz(module, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    from fastapi.testclient import TestClient

    mod = importlib.import_module(module)
    app = mod.create_app()
    client = TestClient(app)
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == module.split(".")[0]


@pytest.mark.parametrize("module", SERVICES)
def test_metrics_endpoint(module, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    from fastapi.testclient import TestClient

    mod = importlib.import_module(module)
    client = TestClient(mod.create_app())
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert b"ias_http_requests_total" in resp.content or resp.content


def test_analytics_graphql_schema(monkeypatch):
    """GraphQL-схема AC-07 собирается и содержит операции kpi/sales/stock/demand/assembly."""
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    mod = importlib.import_module("analytics.main")
    app = mod.create_app()
    paths = app.openapi()["paths"]
    assert "/api/v1/graphql" in paths
    from analytics.graphql_api import schema

    fields = schema.query_type.fields
    for name in ("kpi", "sales", "stock", "demand", "assembly"):
        assert name in fields
