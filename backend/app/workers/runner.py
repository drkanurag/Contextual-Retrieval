"""Standalone durable ingestion worker process with graceful shutdown & outbox processing.

Usage:
    python -m app.workers.runner
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import signal
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, text

from app.config.settings import get_settings
from app.core.cache import get_cache
from app.core.database import dispose_engine, get_session_factory, init_engine, set_tenant_context
from app.core.logging import configure_logging, get_logger
from app.indexing.lexical_store import synchronize_document
from app.models.entities import TransactionalOutboxEvent
from app.workers.ingestion_worker import claim_next_queued_job, process_ingestion_job
from app.workers.leases import new_worker_id

logger = get_logger(__name__)


async def process_pending_outbox_events(limit: int = 50) -> int:
    cfg = get_settings()
    factory = get_session_factory()
    cache = get_cache(cfg.cache_backend, cfg.redis_url, cfg.cache_default_ttl_seconds)
    processed_count = 0
    for _ in range(limit):
        token = str(uuid4())
        async with factory() as dispatch:
            if not cfg.is_postgres:
                return processed_count  # Inline development publishes its local index directly.
            row = (await dispatch.execute(text("SELECT * FROM public.claim_outbox(:token)"), {"token": token})).first()
            await dispatch.commit()
        if row is None:
            break
        async with factory() as db:
            await set_tenant_context(db, str(row[1]))
            ev = (await db.execute(select(TransactionalOutboxEvent).where(
                TransactionalOutboxEvent.id == row[0], TransactionalOutboxEvent.ownership_token == token,
                TransactionalOutboxEvent.lease_expires_at > datetime.now(UTC),
            ).with_for_update())).scalar_one_or_none()
            if ev is None:
                continue
            if ev.event_type.startswith("document."):
                await synchronize_document(db, ev.tenant_id, ev.aggregate_id)
                await asyncio.to_thread(cache.invalidate_tenant, ev.tenant_id)
            ev.processed = True
            ev.lease_expires_at = None
            await db.commit()
            processed_count += 1
    return processed_count


async def run_worker_loop(poll_interval_seconds: float = 1.5) -> None:
    cfg = get_settings()
    configure_logging(cfg.log_level, cfg.log_format)
    cfg.assert_production_safe()
    init_engine(cfg)
    worker_id = new_worker_id()
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop_event.set)

    logger.info("Durable ingestion worker started: %s", worker_id)
    consecutive_errors = 0
    try:
        while not stop_event.is_set():
            try:
                factory = get_session_factory()
                async with factory() as db:
                    job_id = await claim_next_queued_job(db, worker_id=worker_id, lease_seconds=cfg.worker_lease_seconds)
                if job_id is not None:
                    await process_ingestion_job(job_id, cfg)
                await process_pending_outbox_events(limit=5)
                consecutive_errors = 0
                wait_s = poll_interval_seconds
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                consecutive_errors += 1
                logger.error(
                    "Worker loop transient failure (%d): %s",
                    consecutive_errors,
                    type(exc).__name__,
                )
                wait_s = min(60.0, poll_interval_seconds * (2 ** min(consecutive_errors, 5))) + random.uniform(0.0, 2.0)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=wait_s)
    finally:
        await dispose_engine()
        logger.info("Durable ingestion worker stopped cleanly: %s", worker_id)


if __name__ == "__main__":
    asyncio.run(run_worker_loop())
