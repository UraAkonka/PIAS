"""AC-03 РљР»РёРµРЅС‚С‹ API: profiles and requests (A2).

Access rules (section 2.6.1):
- client: create/read own requests and profile only;
- manager/admin: all requests, can create requests for a client, update status;
- supply/engineer: no access to customer contact data.
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ias_common.audit import audit_action
from ias_common.auth import (
    Principal, ROLE_ADMIN, ROLE_CLIENT, ROLE_ENGINEER, ROLE_MANAGER, get_principal,
)
from ias_common.deps import get_db
from ias_common.errors import Conflict, Forbidden, NotFound, Unauthorized, Unprocessable
from ias_common.events import EVENT_REQUEST_CREATED
from ias_common.outbox import add_outbox

from .models import Customer, Request as RequestModel
from .schemas import CustomerCreate, CustomerOut, RequestCreate, RequestOut, RequestStatusUpdate

SERVICE = "customers"
VALID_STATUSES = {"NEW", "ORDERED", "CANCELLED"}

api_router = APIRouter(tags=["customers"])





def _customer_out(c: Customer) -> CustomerOut:
    return CustomerOut(id=str(c.id), owner_subject=c.owner_subject, full_name=c.full_name, email=c.email,
                       phone=c.phone, consent_reference=c.consent_reference, is_active=c.is_active)


def _request_out(r: RequestModel) -> RequestOut:
    return RequestOut(id=str(r.id), customer_id=r.customer_id, budget=r.budget, purpose=r.purpose,
                      preferences=r.preferences or {}, status=r.status, comment=r.comment,
                      created_at=r.created_at, created_by=r.created_by)


async def _get_or_create_customer(session: AsyncSession, owner_subject: str, principal: Principal,
                                  body: CustomerCreate | None = None) -> Customer:
    c = (await session.execute(select(Customer).where(Customer.owner_subject == owner_subject))).scalar_one_or_none()
    if c is not None:
        return c
    c = Customer(
        owner_subject=owner_subject,
        full_name=(body.full_name if body else "") or principal.username,
        email=(body.email if body else "") or principal.email,
        phone=(body.phone if body else ""),
        consent_reference=(body.consent_reference if body else ""),
    )
    session.add(c)
    await session.flush()
    return c


@api_router.get("/customers/me", response_model=CustomerOut)
async def my_profile(request: Request, session: AsyncSession = Depends(get_db),
                     principal: Principal = Depends(get_principal),
                     subject: str | None = Query(default=None)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN)
    # Only manager/admin may look up another subject's profile; a client always gets its own
    target = subject if (subject and principal.has(ROLE_MANAGER, ROLE_ADMIN)) else principal.subject
    c = await _get_or_create_customer(session, target, principal)
    return _customer_out(c)


@api_router.post("/customers", response_model=CustomerOut, status_code=201)
async def create_customer(body: CustomerCreate, request: Request,
                          session: AsyncSession = Depends(get_db),
                          principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN)
    owner = principal.subject
    if principal.has(ROLE_MANAGER, ROLE_ADMIN) and body.owner_subject:
        owner = body.owner_subject
    existing = (await session.execute(select(Customer).where(Customer.owner_subject == owner))).scalar_one_or_none()
    if existing is not None:
        return _customer_out(existing)
    c = await _get_or_create_customer(session, owner, principal, body)
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="customer.create", resource_type="customer", resource_id=str(c.id),
                 correlation_id=request.state.correlation_id)
    return _customer_out(c)


@api_router.get("/customers", response_model=list[CustomerOut])
async def list_customers(session: AsyncSession = Depends(get_db),
                         principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    rows = (await session.execute(select(Customer).order_by(Customer.created_at))).scalars().all()
    return [_customer_out(c) for c in rows]


@api_router.post("/requests", response_model=RequestOut, status_code=201)
async def create_request(body: RequestCreate, request: Request,
                         session: AsyncSession = Depends(get_db),
                         principal: Principal = Depends(get_principal)):
    """AC-03: register a request. A client always gets its own customer_id."""
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN)
    if principal.has(ROLE_CLIENT) and not principal.has(ROLE_MANAGER, ROLE_ADMIN):
        customer = await _get_or_create_customer(session, principal.subject, principal)
        customer_id = str(customer.id)
    else:
        if body.customer_id:
            try:
                cid = uuid.UUID(body.customer_id)
            except ValueError:
                raise NotFound("CUSTOMER_NOT_FOUND", "Customer not found")
            customer = await session.get(Customer, cid)
            if customer is None:
                raise NotFound("CUSTOMER_NOT_FOUND", "Customer not found")
            customer_id = str(customer.id)
        else:
            customer = await _get_or_create_customer(session, principal.subject, principal)
            customer_id = str(customer.id)
    req = RequestModel(
        customer_id=customer_id, budget=body.budget, purpose=body.purpose,
        preferences=body.preferences, comment=body.comment, status="NEW",
        created_by=principal.subject, correlation_id=request.state.correlation_id,
    )
    session.add(req)
    await session.flush()
    add_outbox(session, event_type=EVENT_REQUEST_CREATED, aggregate_id=str(req.id),
               producer=SERVICE, correlation_id=request.state.correlation_id,
               payload={"request_id": str(req.id), "customer_id": customer_id,
                        "budget": req.budget, "purpose": req.purpose, "status": req.status})
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="request.create", resource_type="request", resource_id=str(req.id),
                 correlation_id=request.state.correlation_id, details={"budget": req.budget})
    return _request_out(req)


def _can_see(principal: Principal, req: RequestModel, customer: Customer | None) -> bool:
    if principal.has(ROLE_MANAGER, ROLE_ADMIN):
        return True
    if principal.has(ROLE_CLIENT) and customer is not None and customer.owner_subject == principal.subject:
        return True
    return False


@api_router.get("/requests", response_model=list[RequestOut])
async def list_requests(status: str | None = Query(None),
                        session: AsyncSession = Depends(get_db),
                        principal: Principal = Depends(get_principal)):
    # Инженер видит заявки, чтобы сам сконфигурировать заявку с суммой (без конфигурации)
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER)
    stmt = select(RequestModel).order_by(RequestModel.created_at.desc())
    if status:
        stmt = stmt.where(RequestModel.status == status)
    rows = (await session.execute(stmt)).scalars().all()
    result: list[RequestOut] = []
    for r in rows:
        if principal.has(ROLE_MANAGER, ROLE_ADMIN, ROLE_ENGINEER):
            if principal.has(ROLE_ENGINEER) and not principal.has(ROLE_MANAGER, ROLE_ADMIN):
                # инженеру — только заявки в статусе NEW (ещё не сконфигурированы/не заказаны)
                if r.status != "NEW":
                    continue
            result.append(_request_out(r))
            continue
        customer = await session.get(Customer, uuid.UUID(r.customer_id)) if _is_uuid(r.customer_id) else None
        if _can_see(principal, r, customer):
            result.append(_request_out(r))
    return result


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError):
        return False


async def _get_request_checked(session: AsyncSession, request_id: str, principal: Principal) -> tuple[RequestModel, Customer | None]:
    if not _is_uuid(request_id):
        raise NotFound("REQUEST_NOT_FOUND", "Request not found")
    req = await session.get(RequestModel, uuid.UUID(request_id))
    if req is None:
        raise NotFound("REQUEST_NOT_FOUND", "Request not found")
    customer = await session.get(Customer, uuid.UUID(req.customer_id)) if _is_uuid(req.customer_id) else None
    if not _can_see(principal, req, customer):
        raise Forbidden("ACCESS_DENIED", "Access to this request is denied")
    return req, customer


@api_router.get("/requests/{request_id}", response_model=RequestOut)
async def get_request(request_id: str, session: AsyncSession = Depends(get_db),
                      principal: Principal = Depends(get_principal)):
    principal.require(ROLE_CLIENT, ROLE_MANAGER, ROLE_ADMIN)
    req, _ = await _get_request_checked(session, request_id, principal)
    return _request_out(req)


@api_router.patch("/requests/{request_id}/status", response_model=RequestOut)
async def update_request_status(request_id: str, body: RequestStatusUpdate, request: Request,
                                session: AsyncSession = Depends(get_db),
                                principal: Principal = Depends(get_principal)):
    principal.require(ROLE_MANAGER, ROLE_ADMIN)
    if body.status not in VALID_STATUSES:
        raise Unprocessable("INVALID_STATUS", f"Unknown status: {body.status}")
    req, _ = await _get_request_checked(session, request_id, principal)
    req.status = body.status
    if body.comment is not None:
        req.comment = body.comment
    audit_action(session, service=SERVICE, actor_id=principal.subject, actor_roles=sorted(principal.roles),
                 action="request.status_update", resource_type="request", resource_id=str(req.id),
                 correlation_id=request.state.correlation_id, details={"status": body.status})
    return _request_out(req)



# --------------------------- Регистрация и вход ------------------------------
# Публичные эндпоинты (без токена): регистрация клиента и вход по логину/паролю.
# В демо-режиме пароль проверяется по хэшу в таблице users; после входа фронтенд
# продолжает работу с X-Debug-User/X-Debug-Roles. В production-профиле
# регистрация и вход выполняются через Keycloak (OIDC).

import base64
import hashlib
import hmac
import os

from .schemas import AuthUserOut, LoginIn, LoginOut, RegisterIn
from .models import User as UserModel


def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return f"pbkdf2_sha256$120000${salt}${base64.b64encode(dk).decode()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), b64)
    except Exception:  # noqa: BLE001
        return False


def _auth_user_out(u: UserModel) -> AuthUserOut:
    return AuthUserOut(user_id=str(u.id), username=u.username, full_name=u.full_name,
                       email=u.email, phone=u.phone, role=u.role)


def _make_token(u: UserModel) -> str:
    """Простой подписанный токен (HMAC-SHA256) для демо-режима."""
    secret = os.environ.get("INTERNAL_TOKEN", "change-me-internal-token").encode()
    payload = f"{u.username}:{u.role}:{int(__import__('time').time())}"
    sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode()


@api_router.post("/auth/register", response_model=LoginOut, status_code=201)
async def register(body: RegisterIn, request: Request, session: AsyncSession = Depends(get_db)):
    """Регистрация клиента: создаёт пользователя с ролью client и профиль клиента."""
    if not body.consent:
        raise Unprocessable("CONSENT_REQUIRED", "Требуется согласие на обработку персональных данных")
    existing = (await session.execute(select(UserModel).where(UserModel.username == body.username))).scalar_one_or_none()
    if existing is not None:
        raise Conflict("USERNAME_TAKEN", "Имя пользователя уже занято", {"username": body.username})
    user = UserModel(
        username=body.username, password_hash=_hash_password(body.password),
        full_name=body.full_name or body.username, email=body.email, phone=body.phone,
        role="client", is_active=True,
    )
    session.add(user)
    await session.flush()
    # профиль клиента привязываем к subject = username (в демо-режиме)
    customer = (await session.execute(select(Customer).where(Customer.owner_subject == body.username))).scalar_one_or_none()
    if customer is None:
        customer = Customer(owner_subject=body.username, full_name=user.full_name,
                            email=user.email, phone=user.phone)
        session.add(customer)
    audit_action(session, service=SERVICE, actor_id=body.username, actor_roles=["client"],
                 action="user.register", resource_type="user", resource_id=str(user.id),
                 correlation_id=request.state.correlation_id, details={"username": body.username})
    return LoginOut(token=_make_token(user), user=_auth_user_out(user))


@api_router.post("/auth/login", response_model=LoginOut)
async def auth_login(body: LoginIn, request: Request, session: AsyncSession = Depends(get_db)):
    """Вход по логину и паролю (демо-режим)."""
    user = (await session.execute(select(UserModel).where(UserModel.username == body.username))).scalar_one_or_none()
    if user is None or not user.is_active or not _verify_password(body.password, user.password_hash):
        raise Unauthorized("INVALID_CREDENTIALS", "Неверный логин или пароль")
    audit_action(session, service=SERVICE, actor_id=user.username, actor_roles=[user.role],
                 action="user.login", resource_type="user", resource_id=str(user.id),
                 correlation_id=request.state.correlation_id, details={"username": user.username})
    return LoginOut(token=_make_token(user), user=_auth_user_out(user))


@api_router.get("/auth/me", response_model=AuthUserOut)
async def auth_me(session: AsyncSession = Depends(get_db), principal: Principal = Depends(get_principal)):
    user = (await session.execute(select(UserModel).where(UserModel.username == principal.username))).scalar_one_or_none()
    if user is None:
        raise NotFound("USER_NOT_FOUND", "Пользователь не найден")
    return _auth_user_out(user)