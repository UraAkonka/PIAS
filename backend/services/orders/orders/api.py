"""AC-05 Р—Р°РєР°Р·С‹ Рё СЃРґРµР»РєРё: Р¶РёР·РЅРµРЅРЅС‹Р№ С†РёРєР», РѕСЂРєРµСЃС‚СЂР°С†РёСЏ СЂРµР·РµСЂРІР°, СЃРЅРёРјРѕРє С†РµРЅС‹.

Lifecycle (section 2.7 + РіР»Р°РІР° 3 gap-Р°РЅР°Р»РёР·):
  POST /orders (Idempotency-Key) -> 202
      -> RESERVING -> CONFIRMED (reservation in AC-02) -> OrderConfirmed
      (price snapshot: unit_price_snapshot + unit_cost_snapshot, required_at)
  AC-06: OrderConfirmed -> one assembly job; tests; AssemblyCompleted
  AssemblyCompleted(passed=true) -> READY (only after successful tests, T-05)
  POST /orders/{id}/complete -> 202
      -> COMPLETING -> COMPLETED (Deal + OrderCompleted) or stays COMPLETING
         if the inventory outcome is uncertain (T-05 / section 2.7)
  POST /orders/{id}/cancel -> releases reservation before completion
Reservation happens at confirmation; issue (T-05) uses
POST /internal/v1/reservations/{id}/complete which is idempotent in AC-02.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import (
    Principal, ROLE_ADMIN, ROLE_CLIENT, ROLE_ENGINEER, ROLE_MANAGER, ROLE_SUPPLY, get_principal,
)
from ias_common.clients import response_error
from ias_common.deps import get_db
from ias_common.errors import Conflict, DomainError, Forbidden, NotFound, Unprocessable
from ias_common.events import (
    EVENT_ASSEMBLY_COMPLETED, EVENT_ORDER_CANCELLED, EVENT_ORDER_COMPENSATE, EVENT_ORDER_COMPLETED, EVENT_ORDER_CONFIRMED,
)
from ias_common.outbox import add_outbox, record_inbox

from .idempotency import IdempotencyKey
from .models import Deal, Order, OrderItem
from .schemas import DealOut, OrderCreate, OrderItemOut, OrderOut

logger = logging.getLogger("orders")
SERVICE = "orders"

api_router = APIRouter(tags=["orders"])





def _out(order: Order, items: list[OrderItem] | None = None) -> OrderOut:
    return OrderOut(
        order_id=str(order.id), number=order.number, customer_id=order.customer_id,
        request_id=order.request_id, configuration_id=order.configuration_id,
        configuration_version=order.configuration_version, status=order.status,
        currency=order.currency, reservation_id=order.reservation_id,
        price_snapshot=order.price_snapshot or {},
        items=[OrderItemOut(part_id=i.part_id, sku=i.sku, name=i.name, category=i.category,
                            qty=i.qty, price=i.price, price_version=i.price_version,
                            cost=i.cost) for i in (items or [])],
        version=order.version, created_at=order.created_at, completed_at=order.completed_at,
        required_at=order.required_at, last_error=order.last_error,
        created_by=order.created_by, manager_id=order.manager_id,
    )


async def _items(session: AsyncSession, order_id: str) -> list[OrderItem]:
    rows = (await session.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars().all()
    return list(rows)


async def _get(session: AsyncSession, order_id: str) -> Order:
    try:
        oid = uuid.UUID(order_id)
    except ValueError:
        raise NotFound("ORDER_NOT_FOUND", "Order not found")
    order = await session.get(Order, oid)
    if order is None:
        raise NotFound("ORDER_NOT_FOUND", "Order not found")
    return order


async def _get_for_principal(session: AsyncSession, order_id: str, principal: Principal) -> Order:
    order = await _get(session, order_id)
    if principal.has(ROLE_MANAGER, ROLE_ADMIN, ROLE_SUPPLY, ROLE_ENGINEER):
        return order
    if principal.has(ROLE_CLIENT) and order.customer_id == principal.subject:
        return order
    raise Forbidden("ACCESS_DENIED", "Access to this order is denied")


def _emit(session: AsyncSession, order: Order, event_type: str, request: Request, extra: dict | None = None) -> None:
    payload = {
        "order_id": str(order.id),
        "number": order.number,
        "customer_id": order.customer_id,
        "status": order.status,
        "total_amount": int((order.price_snapshot or {}).get("total_amount", 0)),
        "currency": order.currency,
        "reservation_id": order.reservation_id,
        "configuration_id": order.configuration_id,
        "confirmed_at": order.confirmed_at.isoformat() if order.confirmed_at else None,
        "promised_at": order.required_at.isoformat() if order.required_at else None,
        "items": (order.price_snapshot or {}).get("items", []),
    }
    if extra:
        payload.update(extra)
    add_outbox(
        session, event_type=event_type, aggregate_id=str(order.id), aggregate_version=order.version,
        producer=SERVICE, correlation_id=request.state.correlation_id, payload=payload,
    )


def _increment(order: Order) -> None:
    order.version += 1
    order.updated_at = datetime.now(timezone.utc)


async def _fetch_costs(request: Request, items: list[OrderItem]) -> dict[str, int]:
    """Latest unit purchase cost per part from AC-02 (for unit_cost_snapshot, KPI-03)."""
    settings = request.app.state.settings
    client = request.app.state.ias.client
    costs: dict[str, int] = {}
    part_ids = sorted({i.part_id for i in items})
    if not part_ids:
        return costs
    try:
        resp = await client.get(settings.inventory_url, "/internal/v1/unit-costs",
                                params={"part_ids": ",".join(part_ids)})
        if resp.status_code == 200:
            costs = {str(k): int(v) for k, v in resp.json().items()}
    except DomainError:
        costs = {}
    return costs


async def _reserve(request: Request, order: Order, items: list[OrderItem]) -> tuple[str, bool]:
    settings = request.app.state.settings
    client = request.app.state.ias.client
    body = {
        "order_id": str(order.id),
        "items": [{"part_id": i.part_id, "qty": i.qty} for i in items],
        "ttl_minutes": 120,
    }
    resp = await client.post(
        settings.inventory_url, "/internal/v1/reservations", json=body,
        idempotency_key=f"order:{order.id}",
        correlation_id=request.state.correlation_id,
    )
    if resp.status_code in (200, 201):
        return str(resp.json()["reservation_id"]), resp.status_code == 200
    if resp.status_code == 409:
        raise Conflict("INSUFFICIENT_STOCK", "Not enough stock to reserve",
                       resp.json().get("error", {}).get("details", {}))
    raise response_error(resp, "RESERVATION_FAILED")


@api_router.post("/orders", response_model=OrderOut, status_code=202)
async def create_order(
    body: OrderCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    """Create an order from an approved configuration version; the price is computed server-side."""
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    if idempotency_key:
        existing = (await session.execute(
            select(Order).where(Order.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing is not None:
            return _out(existing, await _items(session, str(existing.id)))
    settings = request.app.state.settings
    client = request.app.state.ias.client
    fwd = {"Authorization": request.headers.get("Authorization", "")}
    if request.headers.get("X-Debug-User"):
        fwd["X-Debug-User"] = request.headers.get("X-Debug-User", "")
        fwd["X-Debug-Roles"] = request.headers.get("X-Debug-Roles", "")
    resp = await client.get(settings.configurator_url, f"/api/v1/configurations/{body.configuration_id}", headers=fwd)
    if resp.status_code == 404:
        raise NotFound("CONFIGURATION_NOT_FOUND", "Configuration not found")
    if resp.status_code >= 400:
        raise response_error(resp, "CONFIGURATOR_ERROR")
    cfg = resp.json()
    if str(cfg["request_id"]) != str(body.request_id):
        raise Unprocessable("CONFIGURATION_MISMATCH", "Configuration does not belong to the request")
    if int(cfg["version"]) != int(body.configuration_version):
        raise Conflict("CONFIGURATION_VERSION_CONFLICT", "Configuration version changed",
                       {"expected": cfg["version"], "got": body.configuration_version})
    if cfg["status"] not in ("DRAFT", "APPROVED"):
        raise Conflict("CONFIGURATION_NOT_ORDERABLE", f"Configuration status is {cfg['status']}")
    cust_resp = await client.get(settings.customers_url, f"/api/v1/requests/{body.request_id}",
                                 headers={"X-Debug-User": principal.subject,
                                          "X-Debug-Roles": "manager"})
    customer_id = None
    request_created_by = None
    if cust_resp.status_code == 200:
        _req = cust_resp.json()
        customer_id = _req.get("customer_id")
        request_created_by = _req.get("created_by")
    if not customer_id:
        customer_id = "unknown"
    # Заказ оформляется от имени клиента-владельца заявки (даже если конфигурацию
    # собрал инженер/менеджер): created_by = автор заявки.
    order_created_by = request_created_by or principal.subject
    # Простой последовательный номер заказа: 001, 002, ... (уникален, виден на всех этапах)
    from sqlalchemy import text as _sa_text
    if session.bind.dialect.name == "postgresql":
        _max_num = (await session.execute(_sa_text(
            "SELECT COALESCE(MAX(number::int), 0) FROM orders WHERE number ~ '^[0-9]+$'"
        ))).scalar_one()
    else:
        _nums = [int(o) for (o,) in (await session.execute(select(Order.number))).all()
                 if str(o).isdigit()]
        _max_num = max(_nums) if _nums else 0
    order_number = f"{int(_max_num) + 1:03d}"
    items = cfg.get("items") or []
    required_at = body.required_at or datetime.now(timezone.utc).replace(microsecond=0)
    snapshot = {
        "configuration_id": cfg["configuration_id"],
        "configuration_version": cfg["version"],
        "rules_version": cfg.get("rules_version", 1),
        "currency": cfg.get("currency", "RUB"),
        "total_amount": int(cfg.get("total_price", 0)),
        "items": [
            {"part_id": i["part_id"], "sku": i["sku"], "name": i["name"], "category": i["category"],
             "qty": i["qty"], "price": i["price"], "price_version": i["price_version"]}
            for i in items
        ],
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    order = Order(
        number=order_number, customer_id=customer_id, request_id=str(body.request_id),
        configuration_id=str(cfg["configuration_id"]), configuration_version=int(cfg["version"]),
        status="RESERVING", price_snapshot=snapshot, currency=snapshot["currency"],
        idempotency_key=idempotency_key, created_by=order_created_by,
        manager_id=body.manager_id or principal.subject, correlation_id=request.state.correlation_id,
        required_at=required_at,
    )
    session.add(order)
    await session.flush()
    for i in items:
        session.add(OrderItem(order_id=str(order.id), part_id=i["part_id"], sku=i["sku"], name=i["name"],
                              category=i["category"], qty=i["qty"], price=i["price"],
                              price_version=i["price_version"]))
    await session.flush()
    order_items = await _items(session, str(order.id))
    costs = await _fetch_costs(request, order_items)
    for oi in order_items:
        if oi.part_id in costs:
            oi.cost = costs[oi.part_id]
    try:
        reservation_id, _ = await _reserve(request, order, order_items)
    except Conflict as exc:
        order.status = "CANCELLED"
        order.cancel_reason = "INSUFFICIENT_STOCK"
        order.last_error = exc.message
        audit_action(session, service=SERVICE, actor_id=principal.subject,
                     actor_roles=sorted(principal.roles), action="order.create_failed",
                     resource_type="order", resource_id=str(order.id),
                     correlation_id=request.state.correlation_id,
                     details={"reason": "INSUFFICIENT_STOCK", "details": exc.details, "number": order_number})
        return _out(order, order_items)
    except DomainError as exc:
        order.last_error = exc.message
        raise
    order.reservation_id = reservation_id
    order.status = "CONFIRMED"
    order.confirmed_at = datetime.now(timezone.utc)
    # refresh cost snapshot at confirmation moment
    snapshot["items"] = [
        {"part_id": oi.part_id, "sku": oi.sku, "name": oi.name, "category": oi.category,
         "qty": oi.qty, "price": oi.price, "price_version": oi.price_version,
         "unit_cost": oi.cost}
        for oi in order_items
    ]
    snapshot["total_cost"] = sum((oi.cost or 0) * oi.qty for oi in order_items)
    order.price_snapshot = snapshot
    _increment(order)
    _emit(session, order, EVENT_ORDER_CONFIRMED, request)
    # Заявка переходит в статус ORDERED — заказ оформлен, дальнейшие действия идут по заказу.
    try:
        await client.patch(settings.customers_url, f"/api/v1/requests/{body.request_id}/status",
                           json={"status": "ORDERED"},
                           headers={"X-Debug-User": principal.subject, "X-Debug-Roles": "manager"})
    except Exception:  # noqa: BLE001
        pass
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="order.confirm", resource_type="order", resource_id=str(order.id),
                 correlation_id=request.state.correlation_id,
                 details={"reservation_id": reservation_id, "total_amount": snapshot["total_amount"], "number": order.number})
    return _out(order, order_items)


@api_router.get("/orders", response_model=list[OrderOut])
async def list_orders(request: Request, status: str | None = Query(None),
                      session: AsyncSession = Depends(get_db),
                      principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_SUPPLY, ROLE_ENGINEER)
    stmt = select(Order).order_by(Order.created_at.desc())
    if status:
        stmt = stmt.where(Order.status == status)
    if principal.has(ROLE_CLIENT) and not principal.has(ROLE_MANAGER, ROLE_ADMIN, ROLE_SUPPLY, ROLE_ENGINEER):
        # Клиент видит свои заказы: по customer_id (если совпал) или по своим заявкам.
        own_request_ids: set[str] = set()
        try:
            settings = request.app.state.settings
            client = request.app.state.ias.client
            fwd: dict[str, str] = {}
            if request.headers.get("Authorization"):
                fwd["Authorization"] = request.headers["Authorization"]
            if request.headers.get("X-Debug-User"):
                fwd["X-Debug-User"] = request.headers.get("X-Debug-User", "")
                fwd["X-Debug-Roles"] = request.headers.get("X-Debug-Roles", "")
            resp = await client.get(settings.customers_url, "/api/v1/requests", headers=fwd)
            if resp.status_code == 200:
                own_request_ids = {str(r["id"]) for r in resp.json()}
        except Exception:  # noqa: BLE001
            own_request_ids = set()
        conds = [Order.customer_id == principal.subject]
        if own_request_ids:
            conds.append(Order.request_id.in_(list(own_request_ids)))
        stmt = stmt.where(or_(*conds))
    rows = (await session.execute(stmt)).scalars().all()
    return [_out(o, await _items(session, str(o.id))) for o in rows]


@api_router.get("/orders/{order_id}", response_model=OrderOut)
async def get_order(order_id: str, request: Request, session: AsyncSession = Depends(get_db),
                    principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_SUPPLY, ROLE_ENGINEER)
    try:
        order = await _get_for_principal(session, order_id, principal)
    except Forbidden:
        # T-07: an attempt to read someone else's order is audited
        audit_action(session, service=SERVICE, actor_id=principal.subject,
                     actor_roles=sorted(principal.roles), action="order.read_denied",
                     resource_type="order", resource_id=order_id, outcome="denied",
                     correlation_id=request.state.correlation_id)
        await session.commit()
        raise
    return _out(order, await _items(session, str(order.id)))


@api_router.post("/orders/{order_id}/complete", response_model=OrderOut, status_code=202)
async def complete_order(order_id: str, request: Request,
                         session: AsyncSession = Depends(get_db),
                         principal: Principal = Depends(get_principal)):
    """T-05: issue the PC. Idempotent write-off in AC-02; uncertain outcome stays COMPLETING."""
    principal.require(ROLE_MANAGER, ROLE_ADMIN, ROLE_SUPPLY)
    order = await _get(session, order_id)
    if order.status == "COMPLETED":
        return _out(order, await _items(session, str(order.id)))
    if order.status == "CANCELLED":
        raise Conflict("ORDER_CANCELLED", "Order is cancelled")
    if order.status not in ("READY", "COMPLETING"):
        raise Conflict("ORDER_NOT_READY", f"Order cannot be completed from status {order.status}")
    if not order.reservation_id:
        raise Conflict("NO_RESERVATION", "Order has no reservation")
    settings = request.app.state.settings
    client = request.app.state.ias.client
    order.status = "COMPLETING"
    _increment(order)
    await session.flush()
    try:
        resp = await client.post(settings.inventory_url,
                                 f"/internal/v1/reservations/{order.reservation_id}/complete",
                                 idempotency_key=f"complete:{order.id}")
    except DomainError as exc:
        order.last_error = exc.message
        _increment(order)
        audit_action(session, service=SERVICE, actor_id=principal.subject,
                     actor_roles=sorted(principal.roles), action="order.complete_uncertain",
                     resource_type="order", resource_id=str(order.id), outcome="failure",
                     correlation_id=request.state.correlation_id, details={"error": exc.message, "number": order.number})
        return _out(order, await _items(session, str(order.id)))
    if resp.status_code >= 400:
        if resp.status_code == 409:
            raise Conflict("RESERVATION_CONFLICT", "Reservation cannot be written off",
                           resp.json().get("error", {}).get("details", {}))
        order.last_error = f"inventory responded {resp.status_code}"
        _increment(order)
        return _out(order, await _items(session, str(order.id)))
    now = datetime.now(timezone.utc)
    existing_deal = (await session.execute(select(Deal).where(Deal.order_id == str(order.id)))).scalar_one_or_none()
    if existing_deal is None:
        session.add(Deal(order_id=str(order.id), amount=int((order.price_snapshot or {}).get("total_amount", 0)),
                         currency=order.currency, completed_at=now))
    order.status = "COMPLETED"
    order.completed_at = now
    order.last_error = None
    _increment(order)
    _emit(session, order, EVENT_ORDER_COMPLETED, request,
          extra={"amount": int((order.price_snapshot or {}).get("total_amount", 0)),
                 "completed_at": now.isoformat()})
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="order.complete", resource_type="order", resource_id=str(order.id),
                 correlation_id=request.state.correlation_id,
                 details={"amount": int((order.price_snapshot or {}).get("total_amount", 0)), "number": order.number})
    return _out(order, await _items(session, str(order.id)))


@api_router.post("/orders/{order_id}/cancel", response_model=OrderOut)
async def cancel_order(order_id: str, request: Request,
                       session: AsyncSession = Depends(get_db),
                       principal: Principal = Depends(get_principal)):
    """Cancel before write-off; releases the reservation in AC-02."""
    principal.require(ROLE_MANAGER, ROLE_ADMIN, ROLE_CLIENT)
    order = await _get_for_principal(session, order_id, principal)
    if order.status in ("COMPLETED", "CANCELLED"):
        return _out(order, await _items(session, str(order.id)))
    if order.status in ("COMPLETING",):
        raise Conflict("ORDER_COMPLETING", "Order is being completed; manual review required")
    settings = request.app.state.settings
    client = request.app.state.ias.client
    if order.reservation_id:
        try:
            await client.post(settings.inventory_url,
                              f"/internal/v1/reservations/{order.reservation_id}/release",
                              idempotency_key=f"release:{order.id}")
        except DomainError as exc:
            order.last_error = exc.message
    order.status = "CANCELLED"
    order.cancelled_at = datetime.now(timezone.utc)
    _increment(order)
    _emit(session, order, EVENT_ORDER_CANCELLED, request)
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="order.cancel", resource_type="order", resource_id=str(order.id),
                 correlation_id=request.state.correlation_id, details={"number": order.number})
    return _out(order, await _items(session, str(order.id)))


@api_router.get("/orders/{order_id}/deal", response_model=DealOut)
async def get_deal(order_id: str, session: AsyncSession = Depends(get_db),
                   principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGER, ROLE_ADMIN, ROLE_CLIENT)
    order = await _get_for_principal(session, order_id, principal)
    deal = (await session.execute(select(Deal).where(Deal.order_id == str(order.id)))).scalar_one_or_none()
    if deal is None:
        raise NotFound("DEAL_NOT_FOUND", "Deal is not created yet")
    return DealOut(deal_id=str(deal.id), order_id=deal.order_id, amount=deal.amount,
                   currency=deal.currency, completed_at=deal.completed_at)


@api_router.get("/deals", response_model=list[DealOut])
async def list_deals(session: AsyncSession = Depends(get_db),
                     principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    rows = (await session.execute(select(Deal).order_by(Deal.completed_at.desc()))).scalars().all()
    return [DealOut(deal_id=str(d.id), order_id=d.order_id, amount=d.amount, currency=d.currency,
                    completed_at=d.completed_at) for d in rows]


# ---------------------- Event consumers ---------------------------------------

async def handle_assembly_completed(settings, envelope: dict[str, Any]) -> None:
    """AC-06 -> AC-05: move an order to READY only if tests passed; idempotent."""
    from ias_common.db_session import create_engine, create_session_factory

    payload = envelope.get("payload") or {}
    order_id = payload.get("order_id")
    if not order_id:
        return
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            try:
                if not await record_inbox(
                    s, event_id=envelope["event_id"],
                    event_type=envelope.get("type", EVENT_ASSEMBLY_COMPLETED),
                    aggregate_id=str(order_id), aggregate_version=int(envelope.get("version", 1)),
                    consumer=SERVICE,
                ):
                    await s.commit()
                    return
                try:
                    oid = uuid.UUID(order_id)
                except ValueError:
                    await s.commit()
                    return
                order = await s.get(Order, oid)
                if order is None:
                    await s.commit()
                    return
                passed = bool(payload.get("passed"))
                if passed and order.status in ("CONFIRMED", "IN_ASSEMBLY"):
                    order.status = "READY"
                    order.version += 1
                    order.updated_at = datetime.now(timezone.utc)
                elif not passed and order.status in ("CONFIRMED", "IN_ASSEMBLY"):
                    order.last_error = payload.get("summary") or "Assembly tests failed"
                await s.commit()
            except Exception:
                await s.rollback()
                raise
    finally:
        await engine.dispose()


async def handle_compensation(settings, envelope: dict[str, Any]) -> None:
    """Compensation for unconfirmed orders: release the reservation (section 2.3)."""
    from ias_common.db_session import create_engine, create_session_factory
    from ias_common.clients import InternalClient

    payload = envelope.get("payload") or {}
    order_id = payload.get("order_id")
    if not order_id:
        return
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as s:
            if not await record_inbox(
                s, event_id=envelope["event_id"], event_type=envelope.get("type", EVENT_ORDER_COMPENSATE),
                aggregate_id=str(order_id), aggregate_version=int(envelope.get("version", 1)),
                consumer=SERVICE,
            ):
                await s.commit()
                return
            try:
                oid = uuid.UUID(order_id)
            except ValueError:
                await s.commit()
                return
            order = await s.get(Order, oid)
            if order is not None and order.status == "RESERVING" and order.reservation_id:
                client = InternalClient(settings)
                await client.post(settings.inventory_url,
                                  f"/internal/v1/reservations/{order.reservation_id}/release")
                order.status = "CANCELLED"
                order.cancel_reason = "COMPENSATION"
                order.version += 1
            await s.commit()
    finally:
        await engine.dispose()



# --------------------------- Внутренние команды ------------------------------
# Автооформление заказа по конфигурации, которую клиент собрал сам:
# AC-04 вызывает этот эндпоинт с X-Internal-Token, когда клиент сохраняет
# собственную конфигурацию — заказ сразу уходит в сборку (OrderConfirmed).

internal_router = APIRouter(tags=["orders-internal"])


def _require_internal(request: Request) -> None:
    settings = request.app.state.settings
    if request.headers.get("X-Internal-Token") != settings.internal_token:
        raise Forbidden("INTERNAL_FORBIDDEN", "Internal token required")


class _AutoOrderBody(OrderCreate):
    created_by: str | None = None
    idempotency_key: str | None = None


@internal_router.post("/orders/from-configuration", response_model=OrderOut, status_code=202)
async def create_order_from_configuration(body: _AutoOrderBody, request: Request,
                                           session: AsyncSession = Depends(get_db)):
    """Создать заказ от имени клиента по его конфигурации (внутренний вызов AC-04)."""
    _require_internal(request)
    from ias_common.auth import Principal

    principal = Principal(subject=body.created_by or "client", username=body.created_by or "client",
                          email="", roles={"client", "manager"})
    return await create_order(OrderCreate(
        request_id=body.request_id, configuration_id=body.configuration_id,
        configuration_version=body.configuration_version, manager_id=body.created_by,
        required_at=body.required_at,
    ), request, body.idempotency_key, session, principal)