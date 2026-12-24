"""Standalone durable ingestion worker process with graceful shutdown & outbox processing.

Usage:
    python -m app.workers.runner
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import signal
import socket
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config.settings import get_settings
from app.core.cache import get_cache
from app.core.database import dispose_engine, get_session_factory, init_engine
from app.core.logging import configure_logging, get_logger
from app.models.entities import DocumentStatus, IngestionJob, TransactionalOutboxEvent
from app.workers.ingestion_worker import claim_next_queued_job, process_ingestion_job

logger = get_logger(__name__)


async def process_pending_outbox_events(limit: int = 50) -> int:
    cfg = get_settings()
    factory = get_session_factory()
    cache = get_cache(cfg.cache_backend, cfg.redis_url, cfg.cache_default_ttl_seconds)
    processed_count = 0
    async with factory() as db:
        events = (
            await db.execute(
                select(TransactionalOutboxEvent)
                .where(TransactionalOutboxEvent.processed.is_(False))
                .order_by(TransactionalOutboxEvent.created_at)
                .limit(limit)
            )
        ).scalars().all()
        for ev in events:
            if ev.event_type.startswith("document."):
                cache.invalidate_tenant(ev.tenant_id)
            ev.processed = True
            processed_count += 1
        if processed_count:
            await db.commit()
    return processed_count


async def schedule_retryable_jobs() -> int:
    """Re-queue FAILED jobs with remaining attempts using exponential backoff + jitter."""
    factory = get_session_factory()
    now = datetime.now(UTC)
    requeued = 0
    async with factory() as db:
        failed_jobs = (
            await db.execute(
                select(IngestionJob).where(
                    IngestionJob.status == DocumentStatus.FAILED.value,
                    IngestionJob.cancel_requested.is_(False),
                    IngestionJob.attempts < IngestionJob.max_attempts,
                )
            )
        ).scalars().all()
        for job in failed_jobs:
            delay_s = min(300.0, (2 ** max(1, job.attempts)) * 5.0) + random.uniform(0.5, 3.0)
            job.status = DocumentStatus.UPLOADED.value
            job.available_at = now + timedelta(seconds=delay_s)
            job.lease_expires_at = None
            requeued += 1
        if requeued:
            await db.commit()
    return requeued


async def run_worker_loop(poll_interval_seconds: float = 1.5) -> None:
    cfg = get_settings()
    configure_logging(cfg.log_level, cfg.log_format)
    cfg.assert_production_safe()
    init_engine(cfg)
    worker_id = f"worker-{socket.gethostname()}"
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, stop_event.set)

    logger.info("Durable ingestion worker started: %s", worker_id)
    try:
        while not stop_event.is_set():
            factory = get_session_factory()
            async with factory() as db:
                job_id = await claim_next_queued_job(db, worker_id=worker_id)
            if job_id is not None:
                await process_ingestion_job(job_id, cfg)
                continue
            await process_pending_outbox_events()
            await schedule_retryable_jobs()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
    finally:
        await dispose_engine()
        logger.info("Durable ingestion worker stopped cleanly: %s", worker_id)


if __name__ == "__main__":
    asyncio.run(run_worker_loop())
