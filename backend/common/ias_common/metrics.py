"""Prometheus metrics shared by all services."""
from __future__ import annotations

from prometheus_client import Counter, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "ias_http_requests_total",
    "Total HTTP requests",
    ["service", "method", "path", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "ias_http_request_duration_seconds",
    "HTTP request duration",
    ["service", "method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
)
KAFKA_LIKE_OUTBOX_PUBLISHED = Counter(
    "ias_outbox_published_total",
    "Published outbox messages",
    ["service"],
)
EVENTS_CONSUMED = Counter(
    "ias_events_consumed_total",
    "Consumed events",
    ["service", "event_type"],
)
EVENTS_FAILED = Counter(
    "ias_events_failed_total",
    "Failed event processing",
    ["service", "event_type"],
)
OUTBOX_BACKLOG_SECONDS = Histogram(
    "ias_outbox_backlog_seconds",
    "Age of the oldest unpublished outbox message",
    ["service"],
    buckets=(0, 0.5, 1, 2, 5, 10, 30, 60, 300),
)
