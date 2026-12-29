"""Application factory shared by every service.

Each service module provides:
    settings_class: subclass of BaseServiceSettings (service_name, database_url, ...)
    models:         list of ORM model modules (for metadata / migrations)
    routers:        list of APIRouters to mount under /api/v1 and /internal/v1
    consumers:      dict[routing_key, async handler(settings, payload)]
    publish_events: list of event types produced by this service (for docs)
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from .auth import JwtValidator
from .clients import InternalClient
from .config import BaseServiceSettings
from .db_session import create_engine, create_session_factory
from .errors import install_error_handlers, request_timer_middleware
from .messaging import Broker
from .metrics import HTTP_REQUEST_DURATION, HTTP_REQUESTS_TOTAL
from .outbox import setup_logging
from .relay import OutboxRelay

logger = logging.getLogger("ias.app")


class ServiceApp:
    """State container exposed as app.state.ias."""

    def __init__(self, settings: BaseServiceSettings, service_code: str):
        self.settings = settings
        self.service_code = service_code
        self.engine = create_engine(settings)
        self.session_factory = create_session_factory(self.engine)
        self.broker = Broker(settings)
        self.client = InternalClient(settings)
        self.relay = OutboxRelay(settings, self.session_factory, self.broker)
        self._consumers: dict[str, Any] = {}
        self._started = False
        self._relay_task = None

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        needs_broker = self.settings.enable_outbox_relay or bool(self._consumers)
        if needs_broker and self.settings.rabbitmq_url:
            try:
                await self.broker.connect()
            except Exception as exc:  # noqa: BLE001
                logger.warning("RabbitMQ unavailable at startup: %s", exc)
        if self._consumers and self.settings.enable_consumers and self.settings.rabbitmq_url:
            try:
                await self.broker.consume(self.service_code, list(self._consumers.keys()), self._dispatch)
            except Exception as exc:  # noqa: BLE001
                logger.warning("consumer start failed: %s", exc)
        if self.settings.enable_outbox_relay and self.settings.rabbitmq_url:
            self.relay.start()

    async def _dispatch(self, envelope: dict[str, Any]) -> None:
        etype = envelope.get("type")
        handler = self._consumers.get(etype)
        if handler is None:
            return
        await handler(self.settings, envelope)

    async def stop(self) -> None:
        await self.relay.stop()
        await self.broker.close()
        await self.engine.dispose()


def _metrics_middleware(service_name: str):
    async def middleware(request: Request, call_next):
        import time

        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start
        path = request.url.path
        # Normalise path parameters to keep cardinality bounded
        route = request.scope.get("route")
        if route is not None and getattr(route, "path", None):
            path = route.path
        HTTP_REQUESTS_TOTAL.labels(service_name, request.method, path, response.status_code).inc()
        HTTP_REQUEST_DURATION.labels(service_name, request.method, path).observe(duration)
        return response

    return middleware


class _RateLimitMiddleware:
    """Simple token-bucket limiter (429) per client IP; protects against overload (STRIDE-D)."""

    def __init__(self, app, rate_per_second: float = 100.0, burst: int = 200):
        self.app = app
        self.rate = rate_per_second
        self.burst = burst
        self._buckets: dict[str, tuple[float, float]] = {}
        import time as _time

        self._time = _time

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict((k.decode().lower(), v.decode()) for k, v in scope.get("headers", []))
        ip = headers.get("x-forwarded-for", scope.get("client", ("-", 0))[0] if scope.get("client") else "-")
        ip = ip.split(",")[0].strip()
        now = self._time.monotonic()
        tokens, last = self._buckets.get(ip, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        if tokens < 1:
            body = b'{"error":{"code":"RATE_LIMITED","message":"Too many requests","details":{}}}'
            await send({
                "type": "http.response.start",
                "status": 429,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            })
            await send({"type": "http.response.body", "body": body})
            return
        self._buckets[ip] = (tokens - 1, now)
        await self.app(scope, receive, send)


def _add_error_audit_middleware(service_code: str):
    """Audit failed authorization attempts (401/403) as AuditEvent (STRIDE-R, T-07).

    The event is written straight to the service's own outbox through the
    transaction-agnostic session factory; a failure here never breaks the
    original response.
    """

    async def middleware(request: Request, call_next):
        response = await call_next(request)
        if response.status_code in (401, 403) and not request.url.path.startswith(("/metrics", "/healthz", "/readyz")):
            try:
                svc: ServiceApp = request.app.state.ias
                if svc is not None:
                    from .audit import audit_action
                    from .db_session import create_session_factory

                    async with svc.session_factory() as session:
                        audit_action(
                            session,
                            service=service_code,
                            actor_id=request.headers.get("X-Debug-User"),
                            actor_roles=(request.headers.get("X-Debug-Roles", "") or "").split(","),
                            action="access.denied",
                            resource_type="endpoint",
                            resource_id=request.url.path,
                            outcome="denied",
                            correlation_id=getattr(request.state, "correlation_id", None),
                            details={"method": request.method, "status": response.status_code},
                        )
                        await session.commit()
            except Exception:  # noqa: BLE001
                logger.debug("error audit skipped", exc_info=True)
        return response

    return middleware


def make_app(
    *,
    settings: BaseServiceSettings,
    service_code: str,
    title: str,
    version: str = "1.0.0",
    api_routers: list | None = None,
    internal_routers: list | None = None,
    consumers: dict[str, Any] | None = None,
    on_startup: Any = None,
    include_metrics_middleware: bool = True,
) -> FastAPI:
    setup_logging(settings.log_level)
    ctx: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc: ServiceApp = app.state.ias
        await svc.start()
        if on_startup is not None:
            await on_startup(svc)
        try:
            yield
        finally:
            await svc.stop()

    app = FastAPI(title=title, version=version, lifespan=lifespan, docs_url="/docs", openapi_url="/openapi.json")
    app.state.settings = settings
    app.state.service_code = service_code
    # Pre-create the service container so tests (and non-lifespan usage) can reach it
    svc = ServiceApp(settings, service_code)
    svc._consumers = consumers or {}
    app.state.jwt_validator = JwtValidator(settings)
    app.state.ias = svc
    from .deps import set_session_factory

    set_session_factory(svc.session_factory)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list or ["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID", "X-Response-Time-Ms", "Idempotency-Replayed"],
    )
    app.middleware("http")(request_timer_middleware())
    app.middleware("http")(_add_error_audit_middleware(service_code))
    if include_metrics_middleware:
        app.middleware("http")(_metrics_middleware(service_code))

    install_error_handlers(app)

    for router in (api_routers or []):
        app.include_router(router, prefix="/api/v1")
    for router in (internal_routers or []):
        app.include_router(router, prefix="/internal/v1")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": service_code}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> Response:
        svc: ServiceApp = request.app.state.ias
        try:
            async with svc.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return Response(content='{"status":"ready"}', media_type="application/json")
        except Exception as exc:  # noqa: BLE001
            return Response(content=f'{{"status":"not_ready","error":"{type(exc).__name__}"}}',
                            status_code=503, media_type="application/json")

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {"service": service_code, "docs": "/docs", "health": "/healthz", "ready": "/readyz"}

    return app
