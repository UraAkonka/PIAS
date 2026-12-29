from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


logger = logging.getLogger("ias.errors")


class DomainError(Exception):
    """Business-rule violation mapped to a structured HTTP error."""

    def __init__(self, code: str, message: str, http_status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}


class NotFound(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_404_NOT_FOUND, details)


class Conflict(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_409_CONFLICT, details)


class Forbidden(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_403_FORBIDDEN, details)


class Unprocessable(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_422_UNPROCESSABLE_ENTITY, details)


class Unauthorized(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_401_UNAUTHORIZED, details)


class ServiceUnavailable(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_503_SERVICE_UNAVAILABLE, details)


class TooManyRequests(DomainError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, status.HTTP_429_TOO_MANY_REQUESTS, details)


def _correlation_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", request.headers.get("X-Correlation-ID", "-"))


def error_body(code: str, message: str, details: dict[str, Any], correlation_id: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {"error": {"code": code, "message": message, "details": details}}
    if correlation_id:
        body["error"]["correlation_id"] = correlation_id
    return body


def install_error_handlers(app) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        return JSONResponse(
            status_code=exc.http_status,
            content=error_body(exc.code, exc.message, exc.details, _correlation_id(request)),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        details = {"errors": [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]}
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=error_body("VALIDATION_ERROR", "Request validation failed", details, _correlation_id(request)),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        code = "HTTP_ERROR"
        if exc.status_code == 401:
            code = "UNAUTHORIZED"
        elif exc.status_code == 403:
            code = "FORBIDDEN"
        elif exc.status_code == 404:
            code = "NOT_FOUND"
        elif exc.status_code == 409:
            code = "CONFLICT"
        elif exc.status_code == 422:
            code = "UNPROCESSABLE_ENTITY"
        elif exc.status_code == 429:
            code = "TOO_MANY_REQUESTS"
        elif exc.status_code == 503:
            code = "SERVICE_UNAVAILABLE"
        message = exc.detail if isinstance(exc.detail, str) else "HTTP error"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(code, message, {}, _correlation_id(request)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error in %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=500,
            content=error_body("INTERNAL_ERROR", "Internal server error", {}, _correlation_id(request)),
        )


def request_timer_middleware():
    """Add X-Correlation-ID and X-Response-Time headers and count HTTP metrics."""

    async def middleware(request: Request, call_next):
        import uuid as _uuid

        cid = request.headers.get("X-Correlation-ID") or str(_uuid.uuid4())
        request.state.correlation_id = cid
        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start
        response.headers["X-Correlation-ID"] = cid
        response.headers["X-Response-Time-Ms"] = f"{duration * 1000:.1f}"
        return response

    return middleware
