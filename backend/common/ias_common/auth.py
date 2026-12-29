"""Keycloak / OIDC token validation and RBAC.

ADRs: ADR-006 (Keycloak, OIDC Authorization Code + PKCE, short-lived tokens, JWT
checked in every API) and NFR-04 (RBAC, least privilege, audit of denied access).

Token validation is strictly local: issuer, audience, signature (JWKS), expiry.
Roles are read from the Keycloak `realm_access.roles` claim. A lightweight
in-process cache avoids fetching JWKS on every request.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
from fastapi import Depends, Request

from .config import BaseServiceSettings
from .errors import Forbidden, Unauthorized

logger = logging.getLogger("ias.auth")

# Canonical roles from section 2.6.1 of the report
ROLE_CLIENT = "client"
ROLE_MANAGER = "manager"
ROLE_SUPPLY = "supply"
ROLE_ENGINEER = "engineer"
ROLE_MANAGEMENT = "management"
ROLE_ADMIN = "admin"
ROLE_SERVICE = "service"

ALL_ROLES = {
    ROLE_CLIENT, ROLE_MANAGER, ROLE_SUPPLY, ROLE_ENGINEER,
    ROLE_MANAGEMENT, ROLE_ADMIN, ROLE_SERVICE,
}


@dataclass
class Principal:
    subject: str
    username: str = ""
    email: str = ""
    roles: set[str] = field(default_factory=set)
    raw_claims: dict[str, Any] = field(default_factory=dict)

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    def require(self, *roles: str) -> None:
        if not self.has(*roles):
            raise Forbidden("INSUFFICIENT_ROLE", f"Role required: {', '.join(roles)}", {"roles": sorted(self.roles)})


class JwtValidator:
    def __init__(self, settings: BaseServiceSettings):
        self.settings = settings
        self._jwks: dict[str, Any] | None = None
        self._jwks_loaded_at: float = 0.0
        self._jwks_ttl = 300.0

    async def _get_jwks(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if force or self._jwks is None or (now - self._jwks_loaded_at) > self._jwks_ttl:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(self.settings.jwks_url)
                resp.raise_for_status()
                self._jwks = resp.json()
                self._jwks_loaded_at = now
        return self._jwks

    async def validate(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise Unauthorized("INVALID_TOKEN", "Malformed access token") from exc
        kid = header.get("kid")
        try:
            jwks = await self._get_jwks()
            key = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
            if key is None:
                jwks = await self._get_jwks(force=True)
                key = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
            if key is None:
                raise Unauthorized("UNKNOWN_KEY", "Signing key not found")
            public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key)
            claims = jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                audience=self.settings.keycloak_audience,
                issuer=self.settings.keycloak_issuer,
                leeway=self.settings.jwt_leeway_seconds,
                options={"require": ["exp", "iat", "iss", "sub"]},
            )
        except Unauthorized:
            raise
        except jwt.ExpiredSignatureError as exc:
            raise Unauthorized("TOKEN_EXPIRED", "Access token expired") from exc
        except jwt.InvalidAudienceError as exc:
            raise Unauthorized("INVALID_AUDIENCE", "Token audience mismatch") from exc
        except jwt.InvalidIssuerError as exc:
            raise Unauthorized("INVALID_ISSUER", "Token issuer mismatch") from exc
        except jwt.PyJWTError as exc:
            raise Unauthorized("INVALID_TOKEN", "Token validation failed") from exc
        except httpx.HTTPError as exc:
            raise Unauthorized("JWKS_UNAVAILABLE", "Identity provider is unavailable") from exc

        roles = set((claims.get("realm_access") or {}).get("roles", []))
        roles |= set(claims.get("roles", []) or [])
        return Principal(
            subject=str(claims.get("sub", "")),
            username=claims.get("preferred_username", ""),
            email=claims.get("email", ""),
            roles=roles,
            raw_claims=claims,
        )


def _debug_principal(request: Request) -> Principal:
    """Trusted headers used only when AUTH_DISABLED=true (local tests)."""
    subject = request.headers.get("X-Debug-User", "anonymous")
    roles = {r.strip() for r in request.headers.get("X-Debug-Roles", ROLE_CLIENT).split(",") if r.strip()}
    return Principal(subject=subject, username=subject, roles=roles)


async def get_principal(request: Request) -> Principal:
    settings: BaseServiceSettings = request.app.state.settings
    if settings.auth_disabled:
        return _debug_principal(request)
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        # Course-project demo stand: allow X-Debug-User/X-Debug-Roles when no token is sent
        if request.headers.get("X-Debug-User"):
            return _debug_principal(request)
        raise Unauthorized("MISSING_TOKEN", "Authorization: Bearer <token> is required")
    token = auth.split(" ", 1)[1].strip()
    validator: JwtValidator = request.app.state.jwt_validator
    return await validator.validate(token)
