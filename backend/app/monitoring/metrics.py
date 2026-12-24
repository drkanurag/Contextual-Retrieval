"""Prometheus observability metrics registry with strictly bounded label cardinality."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS_TOTAL = Counter(
    "ctx_http_requests_total",
    "Total HTTP API requests",
    ["method", "route_template", "status_code"],
    registry=REGISTRY,
)
HTTP_REQUEST_LATENCY_SECONDS = Histogram(
    "ctx_http_request_latency_seconds",
    "HTTP API request latency",
    ["method", "route_template"],
    registry=REGISTRY,
)
RETRIEVAL_QUERIES_TOTAL = Counter(
    "ctx_retrieval_queries_total",
    "Total retrieval queries executed",
    ["mode", "intent"],
    registry=REGISTRY,
)
RETRIEVAL_LATENCY_MS = Histogram(
    "ctx_retrieval_latency_ms",
    "End-to-end retrieval pipeline latency (ms)",
    ["mode"],
    buckets=(5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000),
    registry=REGISTRY,
)
PROVIDER_FALLBACKS_TOTAL = Counter(
    "ctx_provider_fallbacks_total",
    "Explicit provider fallback occurrences",
    ["component", "requested_provider"],
    registry=REGISTRY,
)
INGESTION_JOBS_TOTAL = Counter(
    "ctx_ingestion_jobs_total",
    "Total ingestion jobs by terminal status",
    ["status"],
    registry=REGISTRY,
)
ACTIVE_INGESTION_JOBS = Gauge(
    "ctx_active_ingestion_jobs",
    "Currently running ingestion jobs",
    registry=REGISTRY,
)
PERMISSION_DENIALS_TOTAL = Counter(
    "ctx_permission_denials_total",
    "Authorization denials logged",
    ["resource_type"],
    registry=REGISTRY,
)
CITATION_FAILURES_TOTAL = Counter(
    "ctx_citation_failures_total",
    "Unverified citations stripped by validator",
    registry=REGISTRY,
)
CACHE_EVENTS_TOTAL = Counter(
    "ctx_cache_events_total",
    "Cache lookups by outcome",
    ["outcome"],
    registry=REGISTRY,
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
