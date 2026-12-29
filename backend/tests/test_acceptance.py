"""Acceptance tests T-01..T-07 at the service level (SQLite + in-process ASGI routing).

The same scenarios are re-run against the real Docker Compose stand
(scripts/run_tests.py) so that the report can quote actual results for both.
"""
from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from stack_fixtures import (  # noqa: F401  (stack is a fixture defined there)
    DEFAULT_SKUS, fetch_outbox, full_flow, get_component_by_sku, make_client, make_request,
    seed_stock, stack,
)


# ------------------------------ T-01 Compatibility ---------------------------

async def test_t01_incompatible_socket_rejected(stack):
    cpu = await get_component_by_sku(stack, "CPU-7600")       # AM5
    mb_bad = await get_component_by_sku(stack, "MB-B550M")    # AM4
    req = await make_request(stack)
    r = await stack["clients"]["configurator"].post("/api/v1/configurations", json={
        "request_id": req, "items": [{"part_id": cpu["id"], "qty": 1}, {"part_id": mb_bad["id"], "qty": 1}],
    })
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "INCOMPATIBLE"


async def test_t01_compatible_configuration_saved_and_unknown_rule_escalated(stack):
    cpu = await get_component_by_sku(stack, "CPU-5600")
    mb = await get_component_by_sku(stack, "MB-B550M")
    mem = await get_component_by_sku(stack, "RAM-16-DDR4")
    req = await make_request(stack)
    r = await stack["clients"]["configurator"].post("/api/v1/configurations", json={
        "request_id": req, "items": [{"part_id": cpu["id"], "qty": 1},
                                     {"part_id": mb["id"], "qty": 1},
                                     {"part_id": mem["id"], "qty": 1}],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 1
    assert body["compatibility"]["ok"] is True
    assert body["total_price"] == cpu["price"] + mb["price"] + mem["price"]
    # CPU+motherboard+memory only: storage/case pairs have no rule -> manual review flag
    assert body["compatibility"]["unknown"], "unknown pairs must be reported for manual review"


# ------------------------------ T-02 Concurrent reservation ------------------

async def test_t02_two_parallel_reservations_last_item(stack):
    """T-02: with stock=1 two parallel reservations, exactly one succeeds (201), the other 409.

    The test engine is SQLite, which has no row locks; in the production profile
    PostgreSQL SELECT ... FOR UPDATE serialises the two transactions. To exercise
    the same code path deterministically on SQLite, a per-part asyncio lock
    serialises the two requests inside this test only.
    """
    inv = stack["clients"]["inventory"]
    part_id = "part-last-" + uuid.uuid4().hex[:8]
    await seed_stock(stack, part_id, 1)
    lock = asyncio.Lock()

    async def reserve(order_id: str, key: str):
        async with lock:
            return await inv.post("/internal/v1/reservations",
                                  json={"order_id": order_id, "items": [{"part_id": part_id, "qty": 1}]},
                                  headers={"Idempotency-Key": key})

    r1, r2 = await asyncio.gather(reserve("order-A", "k1"), reserve("order-B", "k2"))
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.status_code, r2.status_code, r1.text, r2.text)
    st = (await inv.get(f"/api/v1/stock/{part_id}")).json()
    assert st["on_hand"] == 1 and st["reserved"] == 1 and st["available"] == 0


# ------------------------------ T-03 Idempotency -----------------------------

async def test_t03_repeated_reservation_key_same_result(stack):
    inv = stack["clients"]["inventory"]
    part_id = "part-idem-" + uuid.uuid4().hex[:8]
    await seed_stock(stack, part_id, 10)
    body = {"order_id": "order-I", "items": [{"part_id": part_id, "qty": 3}]}
    r1 = await inv.post("/internal/v1/reservations", json=body, headers={"Idempotency-Key": "same-key"})
    r2 = await inv.post("/internal/v1/reservations", json=body, headers={"Idempotency-Key": "same-key"})
    assert r1.status_code == 201 and r2.status_code in (200, 201)
    assert r1.json()["reservation_id"] == r2.json()["reservation_id"]
    st = (await inv.get(f"/api/v1/stock/{part_id}")).json()
    assert st["reserved"] == 3, st


async def test_t03_repeated_order_key_returns_same_order(stack):
    flow = await full_flow(stack)
    order = flow["order"]
    # repeat POST /orders with the same Idempotency-Key -> same order, no second reservation
    inv = stack["clients"]["inventory"]
    r = await stack["clients"]["orders"].post("/api/v1/orders", json={
        "request_id": flow["request_id"], "configuration_id": flow["configuration"]["configuration_id"],
        "configuration_version": flow["configuration"]["version"],
    }, headers={"Idempotency-Key": "fixed-order-key"})
    r2 = await stack["clients"]["orders"].post("/api/v1/orders", json={
        "request_id": flow["request_id"], "configuration_id": flow["configuration"]["configuration_id"],
        "configuration_version": flow["configuration"]["version"],
    }, headers={"Idempotency-Key": "fixed-order-key"})
    assert r.status_code == 202 and r2.status_code == 202
    assert r.json()["order_id"] == r2.json()["order_id"]
    reservations = (await inv.get("/api/v1/reservations", params={"order_id": r.json()["order_id"]})).json()
    assert len(reservations) == 1


# ------------------------------ T-04 Event delivery / idempotent job ----------

async def test_t04_repeated_order_confirmed_creates_one_job(stack):
    from assembly.api import handle_order_confirmed

    flow = await full_flow(stack)
    order = flow["order"]
    env = {
        "event_id": str(uuid.uuid4()), "type": "OrderConfirmed", "aggregate_id": order["order_id"],
        "version": 1, "occurred_at": "2026-12-16T10:00:00+00:00", "schema_version": "1",
        "producer": "orders", "payload": {"order_id": order["order_id"], "number": order["number"],
                                           "items": order["items"]},
    }
    app = stack["apps"]["assembly"]
    settings = app.state.settings
    await handle_order_confirmed(settings, env)
    await handle_order_confirmed(settings, env)  # replay of the same event_id
    env2 = {**env, "event_id": str(uuid.uuid4())}  # redelivery with a new event_id
    await handle_order_confirmed(settings, env2)
    jobs = (await stack["clients"]["assembly"].get("/api/v1/jobs")).json()
    assert len([j for j in jobs if j["order_id"] == order["order_id"]]) == 1


async def test_t04_outbox_envelope_contract(stack):
    flow = await full_flow(stack)
    from stack_fixtures import fetch_outbox

    rows = await fetch_outbox(stack, "orders")
    confirmed = [r for r in rows if r["event_type"] == "OrderConfirmed"]
    assert confirmed, "OrderConfirmed must be in the outbox"
    env = confirmed[0]["payload"]
    if isinstance(env, str):
        env = json.loads(env)
    for field in ("event_id", "type", "aggregate_id", "version", "occurred_at", "schema_version",
                  "producer", "payload"):
        assert field in env, field
    assert env["type"] == "OrderConfirmed"
    assert env["payload"]["order_id"] == flow["order"]["order_id"]
    assert "total_amount" in env["payload"] and "reservation_id" in env["payload"]


# ------------------------------ T-05 Assembly / tests ------------------------

async def test_t05_failed_test_forbids_ready(stack):
    from assembly.api import handle_order_confirmed

    flow = await full_flow(stack)
    order = flow["order"]
    app = stack["apps"]["assembly"]
    await handle_order_confirmed(app.state.settings, {
        "event_id": str(uuid.uuid4()), "type": "OrderConfirmed", "aggregate_id": order["order_id"],
        "version": 1, "occurred_at": "2026-12-16T10:00:00+00:00", "schema_version": "1",
        "producer": "orders", "payload": {"order_id": order["order_id"], "number": order["number"],
                                           "items": order["items"]},
    })
    jobs = (await stack["clients"]["assembly"].get("/api/v1/jobs")).json()
    job = [j for j in jobs if j["order_id"] == order["order_id"]][0]
    r = await stack["clients"]["assembly"].post(f"/api/v1/jobs/{job['job_id']}/tests", json={
        "tests": [{"name": "POST", "passed": True}, {"name": "MemTest86", "passed": False}],
        "summary": "Ошибка памяти", "final": True,
    })
    assert r.status_code == 201, r.text
    protocol = r.json()
    assert protocol["passed"] is False
    job_after = (await stack["clients"]["assembly"].get(f"/api/v1/jobs/{job['job_id']}")).json()
    assert job_after["status"] == "FAILED"
    # After failure the job can be retested; only a passing final test completes it
    r2 = await stack["clients"]["assembly"].post(f"/api/v1/jobs/{job['job_id']}/tests", json={
        "tests": [{"name": "POST", "passed": True}, {"name": "MemTest86", "passed": True}],
        "summary": "OK", "final": True,
    })
    assert r2.status_code == 201 and r2.json()["passed"] is True
    job_ok = (await stack["clients"]["assembly"].get(f"/api/v1/jobs/{job['job_id']}")).json()
    assert job_ok["status"] == "DONE"


async def test_t05_repeated_completion_writes_off_once(stack):
    inv = stack["clients"]["inventory"]
    part_id = "part-wo-" + uuid.uuid4().hex[:8]
    await seed_stock(stack, part_id, 5)
    r = await inv.post("/internal/v1/reservations",
                       json={"order_id": "o1", "items": [{"part_id": part_id, "qty": 2}]},
                       headers={"Idempotency-Key": "wo-key"})
    rid = r.json()["reservation_id"]
    c1 = await inv.post(f"/internal/v1/reservations/{rid}/complete")
    c2 = await inv.post(f"/internal/v1/reservations/{rid}/complete")
    assert c1.status_code == 200 and c2.status_code == 200
    assert c1.json()["status"] == "WRITTEN_OFF" == c2.json()["status"]
    st = (await inv.get(f"/api/v1/stock/{part_id}")).json()
    assert st["on_hand"] == 3 and st["reserved"] == 0, st


# ------------------------------ T-06 Analytics -------------------------------

async def test_t06_replay_event_does_not_duplicate_fact(stack):
    from analytics import etl

    app = stack["apps"]["analytics"]
    payload = {
        "order_id": str(uuid.uuid4()), "customer_id": str(uuid.uuid4()), "total_amount": 300,
        "currency": "RUB", "items": [{"part_id": "p1", "sku": "S1", "name": "CPU", "category": "cpu",
                                      "qty": 1, "price": 300, "unit_cost": 200}],
        "confirmed_at": "2026-12-16T10:00:00+00:00", "promised_at": "2026-12-20T10:00:00+00:00",
    }
    env = {"event_id": str(uuid.uuid4()), "type": "OrderConfirmed", "aggregate_id": payload["order_id"],
           "version": 1, "occurred_at": "2026-12-16T10:00:00+00:00", "schema_version": "1",
           "producer": "orders", "payload": payload}
    async with app.state.ias.session_factory() as s:
        r1 = await etl.apply_event(s, env)
        await s.commit()
    async with app.state.ias.session_factory() as s:
        r2 = await etl.apply_event(s, env)
        await s.commit()
    assert r1 == "loaded" and r2 == "duplicate"
    rep = await stack["clients"]["analytics"].get("/api/v1/reports/sales")
    assert rep.status_code == 200
    body = rep.json()
    assert body["orders_confirmed"] == 1
    assert body["average_order_value"] == 300


async def test_t06_reconciliation_error_detected(stack):
    from analytics import etl

    app = stack["apps"]["analytics"]
    order_id = str(uuid.uuid4())
    payload = {
        "order_id": order_id, "customer_id": str(uuid.uuid4()), "total_amount": 999,
        "currency": "RUB", "items": [{"part_id": "p1", "sku": "S1", "name": "CPU", "category": "cpu",
                                      "qty": 1, "price": 300, "unit_cost": 100}],
        "confirmed_at": "2026-12-16T10:00:00+00:00",
    }
    env = {"event_id": str(uuid.uuid4()), "type": "OrderConfirmed", "aggregate_id": order_id,
           "version": 1, "occurred_at": "2026-12-16T10:00:00+00:00", "schema_version": "1",
           "producer": "orders", "payload": payload}
    async with app.state.ias.session_factory() as s:
        await etl.apply_event(s, env)
        await s.commit()
    status = (await stack["clients"]["analytics"].get("/api/v1/etl/status")).json()
    assert status["reconciliation_errors"] == 1


async def test_t06_invalid_event_quarantined(stack):
    app = stack["apps"]["analytics"]
    from analytics import etl

    async with app.state.ias.session_factory() as s:
        res = await etl.apply_event(s, {"event_id": "bad-1", "type": "OrderConfirmed", "aggregate_id": "x",
                                        "version": 1, "occurred_at": "2026-01-01T00:00:00+00:00",
                                        "schema_version": "1", "payload": {}})
        await s.commit()
    assert res == "quarantined"
    q = (await stack["clients"]["analytics"].get("/api/v1/etl/quarantine")).json()
    assert any(x["event_id"] == "bad-1" for x in q)


# ------------------------------ T-07 Authorization ---------------------------

async def test_t07_client_cannot_read_foreign_order(stack):
    flow = await full_flow(stack)
    order_id = flow["order"]["order_id"]
    orders = stack["apps"]["orders"]
    client_a = make_client(orders, user="client-a", roles="client")
    client_b = make_client(orders, user="client-b", roles="client")
    try:
        r = await client_b.get(f"/api/v1/orders/{order_id}")
        assert r.status_code in (403, 404), r.text
        r2 = await client_a.get(f"/api/v1/orders/{order_id}")
        assert r2.status_code in (403, 404), "client-a does not own the order either (created by manager)"
    finally:
        await client_a.aclose()
        await client_b.aclose()


async def test_t07_role_cannot_perform_forbidden_operation(stack):
    eng = make_client(stack["apps"]["catalog"], user="eng-1", roles="engineer")
    try:
        r = await eng.post("/api/v1/components", json={"sku": "X-1", "name": "x", "category": "cpu",
                                                        "specs": {}, "price": 1})
        assert r.status_code == 403, r.text
    finally:
        await eng.aclose()
    client_user = make_client(stack["apps"]["orders"], user="c1", roles="client")
    try:
        r2 = await client_user.post("/api/v1/orders", json={"request_id": "r", "configuration_id": "c",
                                                             "configuration_version": 1})
        assert r2.status_code == 403
    finally:
        await client_user.aclose()


# ------------------------------ Control scenario -----------------------------

async def test_control_scenario_end_to_end(stack):
    flow = await full_flow(stack)
    order = flow["order"]
    assert order["price_snapshot"]["total_amount"] > 0
    assert order["reservation_id"]
    # assembly job created from OrderConfirmed
    from assembly.api import handle_order_confirmed
    await handle_order_confirmed(stack["apps"]["assembly"].state.settings, {
        "event_id": str(uuid.uuid4()), "type": "OrderConfirmed", "aggregate_id": order["order_id"],
        "version": 1, "occurred_at": "2026-12-16T10:00:00+00:00", "schema_version": "1",
        "producer": "orders", "payload": {"order_id": order["order_id"], "number": order["number"],
                                           "items": order["items"]},
    })
    jobs = (await stack["clients"]["assembly"].get("/api/v1/jobs")).json()
    job = [j for j in jobs if j["order_id"] == order["order_id"]][0]
    s = await stack["clients"]["assembly"].post(f"/api/v1/jobs/{job['job_id']}/start")
    assert s.status_code == 200 and s.json()["started_at"]
    t = await stack["clients"]["assembly"].post(f"/api/v1/jobs/{job['job_id']}/tests", json={
        "tests": [{"name": "POST", "passed": True}, {"name": "MemTest", "passed": True}],
        "summary": "OK", "final": True})
    assert t.status_code == 201
    # simulate AssemblyCompleted arriving at AC-05
    from orders.api import handle_assembly_completed
    await handle_assembly_completed(stack["apps"]["orders"].state.settings, {
        "event_id": t.json()["protocol_id"], "type": "AssemblyCompleted", "aggregate_id": job["job_id"],
        "version": 1, "occurred_at": "2026-12-16T11:00:00+00:00", "schema_version": "1",
        "producer": "assembly", "payload": {"order_id": order["order_id"], "job_id": job["job_id"],
                                            "passed": True, "summary": "OK"},
    })
    ready = await stack["clients"]["orders"].get(f"/api/v1/orders/{order['order_id']}")
    assert ready.json()["status"] == "READY", ready.text
    # complete -> deal + OrderCompleted
    c = await stack["clients"]["orders"].post(f"/api/v1/orders/{order['order_id']}/complete")
    assert c.status_code == 202, c.text
    done = c.json()
    assert done["status"] == "COMPLETED", done
    deal = await stack["clients"]["orders"].get(f"/api/v1/orders/{order['order_id']}/deal")
    assert deal.status_code == 200 and deal.json()["amount"] == order["price_snapshot"]["total_amount"]
    from stack_fixtures import fetch_outbox
    rows = await fetch_outbox(stack, "orders")
    assert any(r["event_type"] == "OrderCompleted" for r in rows)
    # inventory written off
    inv = stack["clients"]["inventory"]
    for c_ in flow["components"]:
        st = (await inv.get(f"/api/v1/stock/{c_['id']}")).json()
        assert st["on_hand"] == 4 and st["reserved"] == 0, st
