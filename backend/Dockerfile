# syntax=docker/dockerfile:1.7
# OCI image for the PC-assembly IAS microservices (ADR-002, ADR-005).
# Build context is backend/:  docker build --build-arg SERVICE=catalog -t ias-catalog .
# One Dockerfile builds every service image; SERVICE selects the package.

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

ARG SERVICE=catalog

# Shared runtime first (layer cached across services), then the service package
COPY common /build/common
COPY services/${SERVICE} /build/service

RUN pip install --no-cache-dir --prefix=/install /build/common /build/service

# ------------------------------- runtime --------------------------------------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/service

ARG SERVICE=catalog
ENV SERVICE=${SERVICE}

WORKDIR /app

COPY --from=builder /install /usr/local
COPY --from=builder /build/common /app/common
COPY --from=builder /build/service /app/service

# Non-root user (least privilege, NFR-04)
RUN useradd --create-home --uid 10001 ias && chown -R ias:ias /app
USER ias

WORKDIR /app/service
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status==200 else 1)"

# Migrations run at start-up against the service's own database (ADR-003),
# then the FastAPI app is served on 8000.
CMD ["sh", "-c", "alembic -c alembic.ini upgrade head && exec uvicorn ${SERVICE}.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
