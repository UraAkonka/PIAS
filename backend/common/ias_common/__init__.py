"""Shared runtime for the PC-assembly IAS (курсовой проект).

Every domain service is a small FastAPI application that reuses this package for:
- settings and database access (own logical DB per service, ADR-003);
- JWT validation against Keycloak, RBAC role checks, object ownership (NFR-04, ADR-006);
- transactional outbox + inbox, RabbitMQ publisher/consumer, DLQ (ADR-004);
- unified error envelope and audit publishing (AC-09);
- Prometheus metrics (p95 latency, errors, outbox lag).
"""

__version__ = "1.0.0"
