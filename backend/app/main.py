"""FastAPI application entrypoint with security headers, correlation IDs, rate limiting, and lifespan."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import api_router, health_router
from app.config.settings import Settings, get_settings
from app.core.database import create_all_tables, dispose_engine, get_session_factory, init_engine
from app.core.exceptions import AppError
from app.core.logging import configure_logging, correlation_id_var, get_logger
from app.indexing.manager import get_index_manager
from app.monitoring.metrics import HTTP_REQUEST_LATENCY_SECONDS, HTTP_REQUESTS_TOTAL
from app.security.guards import SlidingWindowRateLimiter
from app.services.bootstrap import seed_database

logger = get_logger(__name__)


def create_app(settings_override: Settings | None = None) -> FastAPI:
    cfg = settings_override or get_settings()
    configure_logging(cfg.log_level, cfg.log_format)
    rate_limiter = SlidingWindowRateLimiter(max_requests=cfg.rate_limit_requests_per_minute, window_seconds=60)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cfg.assert_production_safe()
        init_engine(cfg)
        await create_all_tables()
        factory = get_session_factory()
        async with factory() as db:
            await seed_database(db, cfg)
            await get_index_manager().hydrate_from_db(db, force=True)
        logger.info("Contextual Retrieval AI Platform started (env=%s)", cfg.app_env)
        yield
        await dispose_engine()

    app = FastAPI(
        title=cfg.app_name,
        version="1.0.0",
        description=(
            "Modular, security-hardened Contextual Retrieval AI Platform supporting "
            "Contextual Embeddings, Contextual BM25, Weighted RRF, Reranking, "
            "Grounded Citations, Knowledge Graph, Structured SQL Analytics, and Ablation Evaluation."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID"],
    )

    @app.middleware("http")
    async def security_and_observability_middleware(request: Request, call_next):
        corr_id = request.headers.get("X-Correlation-ID") or uuid.uuid4().hex[:16]
        token = correlation_id_var.set(corr_id)
        t0 = time.perf_counter()
        try:
            # Apply rate limiting to API endpoints (skip health probes in dev/tests if needed)
            if request.url.path.startswith(cfg.api_v1_prefix):
                client_host = request.client.host if request.client else "unknown"
                rate_limiter.check(f"{client_host}:{request.url.path.split('/', maxsplit=4)[-1]}")
            response = await call_next(request)
        except AppError as exc:
            response = JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": exc.message,
                    "code": exc.code,
                    "correlation_id": corr_id,
                    "details": exc.details,
                },
            )
        finally:
            correlation_id_var.reset(token)

        elapsed = time.perf_counter() - t0
        route_label = request.url.path
        HTTP_REQUESTS_TOTAL.labels(method=request.method, route=route_label, status_code=str(response.status_code)).inc()
        HTTP_REQUEST_LATENCY_SECONDS.labels(method=request.method, route=route_label).observe(elapsed)

        # Hardened security headers
        response.headers["X-Correlation-ID"] = corr_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none';"
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.message,
                "code": exc.code,
                "correlation_id": correlation_id_var.get("-"),
                "details": exc.details,
            },
        )

    app.include_router(health_router)
    app.include_router(api_router, prefix=cfg.api_v1_prefix)

    @app.get("/", tags=["Root"])
    async def root() -> dict[str, str]:
        return {
            "service": cfg.app_name,
            "version": "1.0.0",
            "docs": "/docs",
            "api_prefix": cfg.api_v1_prefix,
        }

    return app


app = create_app()
