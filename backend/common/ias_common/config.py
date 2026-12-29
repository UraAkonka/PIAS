from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    """Configuration shared by all services.

    Values come from environment variables so that the same OCI image runs in
    Docker Compose and Kubernetes (ADR-005). Secrets are never baked into images.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "ias-service"
    database_url: str = "postgresql+psycopg://ias:ias@postgres:5432/ias"
    # When auth is disabled the service trusts X-Debug-User / X-Debug-Roles headers.
    # This mode exists ONLY for local tests and demonstrations; both deployment
    # profiles run with auth enabled (see k8s ConfigMap and compose env).
    auth_disabled: bool = False
    rabbitmq_url: str = ""  # empty -> broker/relay disabled (tests, offline demo)
    rabbitmq_exchange: str = "ias.events"
    rabbitmq_dlx: str = "ias.dlx"
    outbox_poll_interval: float = 1.0
    outbox_batch_size: int = 100
    outbox_max_attempts: int = 10
    enable_outbox_relay: bool = True
    enable_consumers: bool = True

    # Internal service base URLs (service discovery by DNS name in Compose/K8s)
    catalog_url: str = "http://catalog:8001"
    inventory_url: str = "http://inventory:8002"
    customers_url: str = "http://customers:8003"
    configurator_url: str = "http://configurator:8004"
    orders_url: str = "http://orders:8005"
    assembly_url: str = "http://assembly:8006"
    analytics_url: str = "http://analytics:8007"
    audit_url: str = "http://audit:8008"
    internal_token: str = "change-me-internal-token"  # shared secret for /internal/v1 APIs
    http_timeout_seconds: float = 5.0

    cors_origins: str = "*"
    log_level: str = "INFO"
    seed_demo_data: bool = False

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def jwks_url(self) -> str:
        if self.keycloak_jwks_url:
            return self.keycloak_jwks_url
        return self.keycloak_issuer.rstrip("/") + "/protocol/openid-connect/certs"


@lru_cache
def get_settings_cls():
    return BaseServiceSettings
