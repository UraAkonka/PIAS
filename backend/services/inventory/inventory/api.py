"""AC-02 РЎРєР»Р°Рґ Рё СЃРЅР°Р±Р¶РµРЅРёРµ API.

Core guarantees (FR-04, T-02, T-03):
- reservation is atomic: all lines or nothing; stock rows are locked with
  SELECT ... FOR UPDATE in deterministic order (deadlock-free);
- Idempotency-Key: a repeated command returns the same reservation and never
  changes stock twice; also the idempotent completion command is repeatable;
- write-off of an active reservation is idempotent (T-05);
- every stock change produces StockChanged + AuditEvent via outbox.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import Principal, ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPPLY, get_principal
from ias_common.errors import Conflict, Forbidden, NotFound, Unprocessable
from ias_common.events import EVENT_STOCK_CHANGED
from ias_common.outbox import add_outbox, OutboxMessage, InboxMessage, ConsumerOffset  # noqa: F401
from .models import Reservation, ReservationItem, Stock, StockMovement, Supply, SupplyItem
from .schemas import (
    ReservationCreate, ReservationItemOut, ReservationOut,
    StockOut, SupplyCreate, SupplyItemOut, SupplyOut,
)
from ias_common.deps import get_db

SERVICE = "inventory"
DEFAULT_WAREHOUSE = "main"

api_router = APIRouter(tags=["inventory"])
internal_router = APIRouter(tags=["inventory-internal"])





def _require_internal(request: Request) -> None:
    """Internal API is only callable with the shared service token (NFR-04)."""
    settings = request.app.state.settings
    if request.headers.get("X-Internal-Token") != settings.internal_token:
        raise Forbidden("INTERNAL_FORBIDDEN", "Internal token required")


# ------------------------------- Stock ---------------------------------------

@api_router.get("/stock/{part_id}", response_model=StockOut)
async def get_stock(part_id: str, warehouse_id: str = Query(DEFAULT_WAREHOUSE),
                    session: AsyncSession = Depends(get_db)):
    """AC-02 read: availability without reserving (section 2.7)."""
    row = (await session.execute(
        select(Stock).where(Stock.part_id == part_id, Stock.warehouse_id == warehouse_id)
    )).scalar_one_or_none()
    if row is None:
        return StockOut(part_id=part_id, warehouse_id=warehouse_id, on_hand=0, reserved=0, available=0, version=0)
    return StockOut(part_id=row.part_id, warehouse_id=row.warehouse_id, on_hand=row.on_hand,
                    reserved=row.reserved, available=row.on_hand - row.reserved, version=row.version)


@api_router.get("/stock", response_model=list[StockOut])
async def list_stock(warehouse_id: str = Query(DEFAULT_WAREHOUSE),
                     session: AsyncSession = Depends(get_db)):
    rows = (await session.execute(select(Stock).where(Stock.warehouse_id == warehouse_id))).scalars().all()
    return [StockOut(part_id=r.part_id, warehouse_id=r.warehouse_id, on_hand=r.on_hand, reserved=r.reserved,
                     available=r.on_hand - r.reserved, version=r.version) for r in rows]


def _stock_out(row: Stock) -> StockOut:
    return StockOut(part_id=row.part_id, warehouse_id=row.warehouse_id, on_hand=row.on_hand,
                    reserved=row.reserved, available=row.on_hand - row.reserved, version=row.version)


@internal_router.get("/unit-costs")
async def unit_costs(part_ids: str = Query(""), session: AsyncSession = Depends(get_db)):
    """Latest purchase unit cost per part from receipts (used for unit_cost_snapshot, KPI-03)."""
    ids = [p.strip() for p in part_ids.split(",") if p.strip()]
    result: dict[str, int] = {}
    if not ids:
        return result
    from sqlalchemy import func

    for pid in ids:
        row = (await session.execute(
            select(StockMovement)
            .where(StockMovement.part_id == pid, StockMovement.kind == "receipt")
            .order_by(StockMovement.created_at.desc())
            .limit(1)
        )).scalar_one_or_none()
        if row is not None and row.ref_id:
            item = (await session.execute(
                select(SupplyItem).where(SupplyItem.supply_id == row.ref_id,
                                         SupplyItem.part_id == pid)
            )).scalars().first()
            if item is not None:
                result[pid] = item.unit_cost
    return result


# ------------------------------- Supplies ------------------------------------

def _supply_out(s: Supply) -> SupplyOut:
    return SupplyOut(id=str(s.id), supplier_id=s.supplier_id, supplier_name=s.supplier_name,
                     document_no=s.document_no, received_at=s.received_at, note=s.note,
                     items=[SupplyItemOut(part_id=i.part_id, qty=i.qty, unit_cost=i.unit_cost) for i in s.items])


@api_router.get("/supplies", response_model=list[SupplyOut])
async def list_supplies(session: AsyncSession = Depends(get_db)):
    rows = (await session.execute(select(Supply).order_by(Supply.received_at.desc()))).scalars().all()
    return [_supply_out(s) for s in rows]


@api_router.post("/supplies", response_model=SupplyOut, status_code=201)
async def create_supply(
    body: SupplyCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    """Accept a supply: increases on_hand of every item atomically."""
    principal.require(ROLE_SUPPLY, ROLE_ADMIN)
    supply = Supply(supplier_id=body.supplier_id, supplier_name=body.supplier_name,
                    document_no=body.document_no, note=body.note)
    session.add(supply)
    await session.flush()
    supply_id = str(supply.id)
    for item in body.items:
        session.add(SupplyItem(supply_id=supply_id, part_id=item.part_id, qty=item.qty,
                               unit_cost=item.unit_cost))
    await session.flush()
    await session.refresh(supply)
    for item in body.items:
        stock = await _lock_stock(session, item.part_id, DEFAULT_WAREHOUSE)
        if stock is None:
            stock = Stock(part_id=item.part_id, warehouse_id=DEFAULT_WAREHOUSE, on_hand=0, reserved=0)
            session.add(stock)
            await session.flush()
        stock.on_hand += item.qty
        stock.version += 1
        session.add(StockMovement(part_id=item.part_id, kind="receipt", qty=item.qty,
                                  ref_id=str(supply.id), actor=principal.subject))
        _emit_stock_changed(session, stock, request)
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="supply.create", resource_type="supply", resource_id=str(supply.id),
                 correlation_id=request.state.correlation_id,
                 details={"items": [i.model_dump() for i in body.items]})
    return _supply_out(supply)


# ------------------------------- Reservations --------------------------------

async def _lock_stock(session: AsyncSession, part_id: str, warehouse_id: str) -> Stock | None:
    stmt = (
        select(Stock)
        .where(Stock.part_id == part_id, Stock.warehouse_id == warehouse_id)
        .with_for_update()
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is not None:
        # Touch the row so SQLAlchemy issues a real UPDATE at flush time
        row.version = row.version
    return row


def _emit_stock_changed(session: AsyncSession, stock: Stock, request: Request, cause: str | None = None) -> None:
    add_outbox(
        session,
        event_type=EVENT_STOCK_CHANGED,
        aggregate_id=stock.part_id,
        aggregate_version=stock.version,
        producer=SERVICE,
        correlation_id=getattr(request.state, "correlation_id", None),
        payload={
            "part_id": stock.part_id,
            "warehouse_id": stock.warehouse_id,
            "on_hand": stock.on_hand,
            "reserved": stock.reserved,
            "available": stock.on_hand - stock.reserved,
            "version": stock.version,
            "cause": cause,
        },
    )


def _reservation_out(r: Reservation) -> ReservationOut:
    items = [ReservationItemOut(part_id=i.part_id, qty=i.qty) for i in r.items]
    return ReservationOut(
        reservation_id=str(r.id), order_id=r.order_id, status=r.status,
        items=items,
        expires_at=r.expires_at, created_at=r.created_at,
    )


def _normalize_items(items: list) -> list[tuple[str, int]]:
    merged: dict[str, int] = {}
    for it in items:
        merged[it.part_id] = merged.get(it.part_id, 0) + it.qty
    return sorted(merged.items())


@api_router.post("/reservations", response_model=ReservationOut, status_code=201)
@internal_router.post("/reservations", response_model=ReservationOut, status_code=201)
async def create_reservation(
    body: ReservationCreate,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_db),
):
    """T-02/T-03: atomic reserve with row locks; Idempotency-Key returns the same result."""
    if idempotency_key is None:
        idempotency_key = None
    if idempotency_key:
        existing = (await session.execute(
            select(Reservation).where(Reservation.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing is not None:
            rows = (await session.execute(
                select(ReservationItem).where(ReservationItem.reservation_id == str(existing.id))
            )).scalars().all()
            return ReservationOut(
                reservation_id=str(existing.id), order_id=existing.order_id, status=existing.status,
                items=[ReservationItemOut(part_id=i.part_id, qty=i.qty) for i in rows],
                expires_at=existing.expires_at, created_at=existing.created_at,
            )
    items = _normalize_items(body.items)
    if not items:
        raise Unprocessable("EMPTY_ITEMS", "Reservation must contain at least one item")
    # Lock rows in deterministic order to avoid deadlocks between concurrent requests.
    # On PostgreSQL SELECT ... FOR UPDATE serialises competing reservations on the same
    # part, so the second transaction sees the updated reserved value (T-02).
    stocks: dict[str, Stock] = {}
    for part_id, qty in items:
        stock = await _lock_stock(session, part_id, DEFAULT_WAREHOUSE)
        if stock is None:
            raise Conflict("INSUFFICIENT_STOCK", f"Not enough stock for part {part_id}",
                           {"part_id": part_id, "available": 0, "requested": qty})
        stocks[part_id] = stock
    shortages = []
    for part_id, qty in items:
        st = stocks[part_id]
        available = st.on_hand - st.reserved
        if available < qty:
            shortages.append({"part_id": part_id, "available": available, "requested": qty})
    if shortages:
        raise Conflict("INSUFFICIENT_STOCK", "Not enough stock", {"shortages": shortages})
    reservation = Reservation(
        order_id=body.order_id,
        status="ACTIVE",
        idempotency_key=idempotency_key,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=body.ttl_minutes),
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    session.add(reservation)
    try:
        await session.flush()
    except IntegrityError:
        # Two identical commands with the same Idempotency-Key: the other one won.
        await session.rollback()
        if idempotency_key:
            existing = (await session.execute(
                select(Reservation).where(Reservation.idempotency_key == idempotency_key)
            )).scalar_one_or_none()
            if existing is not None:
                rows = (await session.execute(
                    select(ReservationItem).where(ReservationItem.reservation_id == str(existing.id))
                )).scalars().all()
                return ReservationOut(
                    reservation_id=str(existing.id), order_id=existing.order_id, status=existing.status,
                    items=[ReservationItemOut(part_id=i.part_id, qty=i.qty) for i in rows],
                    expires_at=existing.expires_at, created_at=existing.created_at,
                )
        raise Conflict("IDEMPOTENCY_CONFLICT", "Reservation with this Idempotency-Key already exists")
    reservation_id = str(reservation.id)
    out_items = []
    for p, q in items:
        session.add(ReservationItem(reservation_id=reservation_id, part_id=p, qty=q))
        out_items.append(ReservationItemOut(part_id=p, qty=q))
    await session.flush()
    for part_id, qty in items:
        st = stocks[part_id]
        st.reserved += qty
        st.version += 1
        session.add(StockMovement(part_id=part_id, kind="reserve", qty=qty, ref_id=str(reservation.id)))
        _emit_stock_changed(session, st, request, cause="reserve")
    await session.flush()
    audit_action(session, service=SERVICE, actor_id=request.headers.get("X-Service", "manager"),
                 actor_roles=[], action="reservation.create", resource_type="reservation",
                 resource_id=str(reservation.id), correlation_id=request.state.correlation_id,
                 details={"order_id": body.order_id, "items": [{"part_id": p, "qty": q} for p, q in items]})
    return ReservationOut(
        reservation_id=reservation_id, order_id=reservation.order_id, status=reservation.status,
        items=out_items, expires_at=reservation.expires_at, created_at=reservation.created_at,
    )


@internal_router.get("/reservations/{reservation_id}", response_model=ReservationOut)
@api_router.get("/reservations/{reservation_id}", response_model=ReservationOut)
async def get_reservation(reservation_id: str, session: AsyncSession = Depends(get_db)):
    r = await _get_reservation(session, reservation_id)
    return _reservation_out(r)


async def _load_items(session: AsyncSession, reservation_id: str) -> list[ReservationItem]:
    rows = (await session.execute(
        select(ReservationItem).where(ReservationItem.reservation_id == reservation_id)
    )).scalars().all()
    # Plain (non-ORM) rows: attaching ORM instances to Reservation.items would trigger
    # back-population UPDATE statements (reservation_id is a plain String column).
    return [ReservationItem(id=r.id, reservation_id=str(r.reservation_id), part_id=r.part_id, qty=r.qty)
            for r in rows]


async def _get_reservation(session: AsyncSession, reservation_id: str) -> Reservation:
    try:
        rid = uuid.UUID(reservation_id)
    except ValueError:
        raise NotFound("RESERVATION_NOT_FOUND", "Reservation not found", {"id": reservation_id})
    r = await session.get(Reservation, rid)
    if r is None:
        raise NotFound("RESERVATION_NOT_FOUND", "Reservation not found", {"id": reservation_id})
    # Read items as detached plain rows (no back-population, no lazy IO)
    rows = (await session.execute(
        select(ReservationItem).where(ReservationItem.reservation_id == str(rid))
    )).scalars().all()
    r.items = [ReservationItem(id=x.id, reservation_id=str(x.reservation_id), part_id=x.part_id, qty=x.qty)
               for x in rows]
    return r


@internal_router.post("/reservations/{reservation_id}/release", response_model=ReservationOut)
async def release_reservation(reservation_id: str, request: Request,
                              session: AsyncSession = Depends(get_db)):
    """Idempotent release: 200 for an active reservation, already released -> 200 as well (section 2.7)."""
    r = await _get_reservation(session, reservation_id)
    if r.status == "RELEASED":
        return _reservation_out(r)
    if r.status == "WRITTEN_OFF":
        return _reservation_out(r)
    items = sorted(((i.part_id, i.qty) for i in r.items))
    for part_id, qty in items:
        st = await _lock_stock(session, part_id, DEFAULT_WAREHOUSE)
        if st is None:
            continue
        st.reserved = max(0, st.reserved - qty)
        st.version += 1
        session.add(StockMovement(part_id=part_id, kind="release", qty=-qty, ref_id=str(r.id)))
        _emit_stock_changed(session, st, request, cause="release")
    r.status = "RELEASED"
    r.released_at = datetime.now(timezone.utc)
    audit_action(session, service=SERVICE, actor_id=request.headers.get("X-Service", "orders"),
                 actor_roles=[], action="reservation.release", resource_type="reservation",
                 resource_id=str(r.id), correlation_id=request.state.correlation_id,
                 details={"order_id": r.order_id})
    return _reservation_out(r)


@internal_router.post("/reservations/{reservation_id}/complete", response_model=ReservationOut)
async def complete_reservation(reservation_id: str, request: Request,
                               session: AsyncSession = Depends(get_db)):
    """T-05: idempotent write-off. A repeated command never writes off twice.

    - ACTIVE      -> WRITTEN_OFF: on_hand -= qty, reserved -= qty
    - WRITTEN_OFF -> returns the same result (idempotent)
    - RELEASED    -> 409 (reservation was released, nothing to write off)
    """
    r = await _get_reservation(session, reservation_id)
    if r.status == "WRITTEN_OFF":
        return _reservation_out(r)
    if r.status == "RELEASED":
        raise Conflict("RESERVATION_RELEASED", "Reservation was already released", {"reservation_id": reservation_id})
    items = sorted(((i.part_id, i.qty) for i in r.items))
    for part_id, qty in items:
        st = await _lock_stock(session, part_id, DEFAULT_WAREHOUSE)
        if st is None:
            raise Conflict("STOCK_NOT_FOUND", f"Stock row missing for part {part_id}")
    for part_id, qty in items:
        st = await _lock_stock(session, part_id, DEFAULT_WAREHOUSE)
        assert st is not None
        st.on_hand -= qty
        st.reserved = max(0, st.reserved - qty)
        st.version += 1
        session.add(StockMovement(part_id=part_id, kind="write_off", qty=-qty, ref_id=str(r.id)))
        _emit_stock_changed(session, st, request, cause="write_off")
    r.status = "WRITTEN_OFF"
    r.written_off_at = datetime.now(timezone.utc)
    audit_action(session, service=SERVICE, actor_id=request.headers.get("X-Service", "orders"),
                 actor_roles=[], action="reservation.write_off", resource_type="reservation",
                 resource_id=str(r.id), correlation_id=request.state.correlation_id,
                 details={"order_id": r.order_id})
    return _reservation_out(r)


@api_router.get("/reservations", response_model=list[ReservationOut])
async def list_reservations(order_id: str | None = Query(None),
                            session: AsyncSession = Depends(get_db)):
    stmt = select(Reservation).order_by(Reservation.created_at.desc())
    if order_id:
        stmt = stmt.where(Reservation.order_id == order_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [_reservation_out(r) for r in rows]

