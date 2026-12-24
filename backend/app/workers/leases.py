"""Atomic claims and ownership fencing shared by inline tests and durable workers."""
from __future__ import annotations

import asyncio
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session_factory, set_tenant_context
from app.models.entities import IngestionJob

PROCESSING = ("VALIDATING", "PARSING", "CHUNKING", "CONTEXTUALIZING", "EMBEDDING", "INDEXING")


class LostLease(RuntimeError):
    pass


@dataclass(frozen=True)
class JobClaim:
    id: str
    tenant_id: str
    token: str
    lease_seconds: int


def new_worker_id() -> str:
    return f"{socket.gethostname()}-{uuid4()}"


async def claim_next_queued_job(db: AsyncSession, *, worker_id: str | None = None,
                                lease_seconds: int = 90, job_id: str | None = None) -> JobClaim | None:
    token = str(uuid4())
    if db.get_bind().dialect.name == "postgresql":
        if job_id is not None:
            raise ValueError("Production dispatch cannot select an arbitrary job.")
        row = (await db.execute(text("SELECT * FROM public.claim_ingestion(:worker,:token,:seconds)"),
                                {"worker": worker_id or new_worker_id(), "token": token, "seconds": lease_seconds})).first()
    else:
        now = datetime.now(UTC)
        eligible = and_(IngestionJob.cancel_requested.is_(False), IngestionJob.available_at <= now,
                        IngestionJob.attempts < IngestionJob.max_attempts,
                        or_(IngestionJob.status.in_(("UPLOADED", "FAILED")),
                            and_(IngestionJob.status.in_(PROCESSING), IngestionJob.lease_expires_at < now)))
        candidate = select(IngestionJob.id).where(eligible).order_by(IngestionJob.created_at).limit(1)
        if job_id:
            candidate = candidate.where(IngestionJob.id == job_id)
        row = (await db.execute(update(IngestionJob).where(IngestionJob.id == candidate.scalar_subquery(), eligible)
            .values(status="VALIDATING", ownership_token=token, worker_id=worker_id or new_worker_id(),
                    lease_expires_at=now+timedelta(seconds=lease_seconds), started_at=now,
                    attempts=IngestionJob.attempts+1, completed_at=None)
            .returning(IngestionJob.id, IngestionJob.tenant_id))).first()
    await db.commit()
    return JobClaim(str(row[0]), str(row[1]), token, lease_seconds) if row else None


async def fence(db: AsyncSession, claim: JobClaim) -> IngestionJob:
    """Take the queue row lock until commit; stale owners cannot mutate/activate."""
    job = (await db.execute(select(IngestionJob).where(
        IngestionJob.id == claim.id, IngestionJob.tenant_id == claim.tenant_id,
        IngestionJob.ownership_token == claim.token, IngestionJob.status.in_(PROCESSING),
        IngestionJob.lease_expires_at > datetime.now(UTC),
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if job is None:
        raise LostLease("Job ownership expired or was replaced.")
    return job


async def heartbeat(claim: JobClaim, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=claim.lease_seconds / 3)
            return
        except TimeoutError:
            pass
        async with get_session_factory()() as db:
            await set_tenant_context(db, claim.tenant_id)
            row = (await db.execute(update(IngestionJob).where(
                IngestionJob.id == claim.id, IngestionJob.ownership_token == claim.token,
                IngestionJob.lease_expires_at > datetime.now(UTC), IngestionJob.status.in_(PROCESSING),
            ).values(lease_expires_at=datetime.now(UTC)+timedelta(seconds=claim.lease_seconds))
             .returning(IngestionJob.id))).first()
            await db.commit()
            if row is None:
                return
