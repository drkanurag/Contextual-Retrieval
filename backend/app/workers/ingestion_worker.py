"""Durable ingestion worker with lease claims, monotonic activation, and transactional outbox."""

from __future__ import annotations

import asyncio
import contextlib
import math
import random
import re
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.chunking.chunkers import chunk_document
from app.config.settings import Settings, get_settings
from app.contextualization.engine import contextualize_chunks, get_contextualizer
from app.core.cache import get_cache
from app.core.database import get_session_factory, set_tenant_context
from app.core.logging import get_logger
from app.embeddings.providers import get_embedding_provider
from app.indexing.lexical_store import synchronize_document
from app.indexing.manager import get_index_manager
from app.indexing.pgvector_store import upsert_pgvector_embedding
from app.knowledge_graph.graph import index_chunk_into_kg, remove_stale_kg_versions
from app.models.entities import (
    ContextualMetadata,
    Document,
    DocumentChunk,
    DocumentSection,
    DocumentStatus,
    DocumentVersion,
    EmbeddingRecord,
    IngestionFailure,
    IngestionJob,
    TransactionalOutboxEvent,
)
from app.monitoring.metrics import ACTIVE_INGESTION_JOBS, INGESTION_JOBS_TOTAL
from app.parsing.parsers import parse_document
from app.security.authorization import bump_tenant_permission_version
from app.storage.object_store import get_object_storage
from app.workers.leases import JobClaim, LostLease, claim_next_queued_job, fence, heartbeat

logger = get_logger(__name__)


_SECRET_REDACT_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-]+|sk-[A-Za-z0-9_\-]{8,}|https?://[^/\s:@]+:[^/\s@]+@)",
    re.IGNORECASE,
)


def _sanitize_ingestion_error(exc: Exception, *, max_len: int = 400) -> str:
    msg = _SECRET_REDACT_RE.sub("[redacted]", str(exc))
    msg = re.sub(r"\s+", " ", msg).strip()
    return f"{type(exc).__name__}: {msg}"[:max_len] if msg else type(exc).__name__


async def _update_stage(
    db: AsyncSession,
    job: IngestionJob,
    doc: Document,
    ver: DocumentVersion,
    status: DocumentStatus,
    progress: float,
    stage_timings: dict[str, float],
) -> bool:
    await fence(db, db.info["claim"])
    if job.cancel_requested:
        job.status = DocumentStatus.CANCELLED.value
        job.completed_at = datetime.now(UTC)
        ver.status = DocumentStatus.CANCELLED.value
        if doc.active_version == 0:
            doc.status = DocumentStatus.CANCELLED.value
        await db.commit()
        INGESTION_JOBS_TOTAL.labels(status=DocumentStatus.CANCELLED.value).inc()
        return False

    job.status = status.value
    job.stage_progress = progress
    job.stage_timings_json = dict(stage_timings)
    ver.status = status.value
    if doc.active_version == 0:
        doc.status = status.value
    await db.commit()
    return True


async def process_ingestion_job(job_id: str | JobClaim, settings: Settings | None = None) -> None:
    """Execute end-to-end ingestion lifecycle with atomic, monotonic revision activation."""
    cfg = settings or get_settings()
    factory = get_session_factory()
    if isinstance(job_id, JobClaim):
        claim = job_id
    else:
        if cfg.ingestion_mode == "durable":
            raise ValueError("Durable processing requires a verified queue claim.")
        async with factory() as claim_db:
            claimed = await claim_next_queued_job(claim_db, job_id=job_id, lease_seconds=cfg.worker_lease_seconds)
        if claimed is None:
            return
        claim = claimed
    job_id = claim.id
    stop_heartbeat = asyncio.Event()
    renewal: asyncio.Task[None] | None = None
    ACTIVE_INGESTION_JOBS.inc()
    stage_timings: dict[str, float] = {}
    current_stage = DocumentStatus.VALIDATING.value
    committed_activation = False

    try:
        renewal = asyncio.create_task(heartbeat(claim, stop_heartbeat))
        try:
            storage = get_object_storage(cfg)
            embedder = get_embedding_provider(cfg)
            contextualizer = get_contextualizer(cfg)
            idx_mgr = get_index_manager()
            cache = get_cache(cfg.cache_backend, cfg.redis_url, cfg.cache_default_ttl_seconds)
        except Exception as init_exc:
            safe_err = f"Provider initialization failed ({type(init_exc).__name__})."
            async with factory() as err_db:
                await set_tenant_context(err_db, claim.tenant_id)
                try:
                    await fence(err_db, claim)
                except LostLease:
                    return
                ejob = (await err_db.execute(select(IngestionJob).where(IngestionJob.id == job_id))).scalar_one_or_none()
                if ejob:
                    ejob.status = DocumentStatus.FAILED.value if ejob.attempts < ejob.max_attempts else DocumentStatus.DEAD_LETTER.value
                    ejob.available_at = datetime.now(UTC) + timedelta(seconds=min(300, 5 * 2 ** ejob.attempts))
                    ejob.error_message = safe_err
                    ejob.lease_expires_at = None
                    ejob.completed_at = datetime.now(UTC)
                    ever = (await err_db.execute(select(DocumentVersion).where(DocumentVersion.id == ejob.document_version_id))).scalar_one_or_none()
                    if ever:
                        ever.status = ejob.status
                        ever.is_active = False
                    edoc = (await err_db.execute(select(Document).where(Document.id == ejob.document_id))).scalar_one_or_none()
                    if edoc and edoc.active_version == 0:
                        edoc.status = ejob.status
                        edoc.error_message = safe_err
                    err_db.add(
                        IngestionFailure(
                            job_id=ejob.id,
                            tenant_id=ejob.tenant_id,
                            document_id=ejob.document_id,
                            stage=current_stage,
                            error_type=type(init_exc).__name__,
                            error_detail=safe_err,
                            retryable=ejob.attempts < ejob.max_attempts,
                            quarantined=ejob.attempts >= ejob.max_attempts,
                        )
                    )
                    await err_db.commit()
            INGESTION_JOBS_TOTAL.labels(status=DocumentStatus.FAILED.value).inc()
            logger.error("Ingestion job %s failed during initialization: %s", job_id, type(init_exc).__name__)
            return
        async with factory() as db:
            await set_tenant_context(db, claim.tenant_id)
            db.info["claim"] = claim
            job = (await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))).scalar_one_or_none()
            if job is None or job.cancel_requested:
                return
            doc = (await db.execute(select(Document).where(Document.id == job.document_id))).scalar_one_or_none()
            ver = (
                await db.execute(select(DocumentVersion).where(DocumentVersion.id == job.document_version_id))
            ).scalar_one_or_none()
            if doc is None or ver is None:
                job.status = DocumentStatus.FAILED.value
                job.error_message = "Associated document or version missing."
                await db.commit()
                return

            await fence(db, claim)
            # A retry restarts deterministically. Partial sections from earlier stage
            # commits are removed; chunks and vectors are committed only at activation.
            await db.execute(delete(DocumentSection).where(DocumentSection.document_version_id == ver.id))
            await db.execute(delete(DocumentChunk).where(DocumentChunk.document_version_id == ver.id))
            ver.index_generation = cfg.index_generation

            try:
                # 1. VALIDATING
                current_stage = DocumentStatus.VALIDATING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.VALIDATING, 0.1, stage_timings):
                    return
                raw_bytes = await asyncio.to_thread(storage.get, ver.storage_key)
                stage_timings["validating_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

                # 2. PARSING
                current_stage = DocumentStatus.PARSING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.PARSING, 0.25, stage_timings):
                    return
                parsed = await asyncio.to_thread(
                    parse_document,
                    filename=doc.filename,
                    extension=doc.file_extension,
                    content=raw_bytes,
                    title=doc.title,
                    enable_pii_redaction=cfg.enable_pii_redaction,
                )
                ver.extracted_text = parsed.full_text
                doc.language = parsed.language
                doc.page_count = parsed.page_count
                doc.quality_report_json = parsed.quality_report
                for sec in parsed.sections:
                    db.add(
                        DocumentSection(
                            document_id=doc.id,
                            document_version_id=ver.id,
                            tenant_id=doc.tenant_id,
                            heading=sec.heading,
                            level=sec.level,
                            page_number=sec.page_number,
                            order_index=sec.order_index,
                        )
                    )
                stage_timings["parsing_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

                # 3. CHUNKING
                current_stage = DocumentStatus.CHUNKING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.CHUNKING, 0.42, stage_timings):
                    return
                drafts = chunk_document(
                    parsed=parsed,
                    document_id=doc.id,
                    document_version=ver.version_number,
                    tenant_id=doc.tenant_id,
                    source_id=doc.source_id,
                    strategy=ver.chunking_strategy,
                    chunk_size=ver.chunk_size,
                    chunk_overlap=ver.chunk_overlap,
                )
                if not drafts:
                    raise ValueError("Document produced zero chunks after parsing.")
                stage_timings["chunking_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

                # 4. CONTEXTUALIZING (bounded parallel + neighbor-aware)
                current_stage = DocumentStatus.CONTEXTUALIZING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.CONTEXTUALIZING, 0.6, stage_timings):
                    return
                ctx_results = await contextualize_chunks(
                    chunks=drafts,
                    full_document_text=parsed.full_text,
                    provider=contextualizer,
                    prompt_version=cfg.contextualizer_prompt_version,
                    cache=cache,
                    tenant_id=doc.tenant_id,
                    concurrency=cfg.contextualizer_concurrency,
                    allow_fallback=cfg.allow_provider_fallback,
                )
                ctx_by_id = {r.chunk_id: r for r in ctx_results}
                stage_timings["contextualizing_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

                # 5. EMBEDDING (original + contextual variants for clean ablation)
                current_stage = DocumentStatus.EMBEDDING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.EMBEDDING, 0.78, stage_timings):
                    return
                orig_texts = [d.original_text for d in drafts]
                ctx_texts = [ctx_by_id[d.chunk_id].contextualized_text for d in drafts]
                std_vectors = await asyncio.to_thread(embedder.embed_documents, orig_texts)
                ctx_vectors = await asyncio.to_thread(embedder.embed_documents, ctx_texts)
                stage_timings["embedding_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

                # 6. INDEXING (final cancellation & monotonic version check before atomic swap)
                current_stage = DocumentStatus.INDEXING.value
                t0 = time.perf_counter()
                if not await _update_stage(db, job, doc, ver, DocumentStatus.INDEXING, 0.92, stage_timings):
                    return

                await fence(db, claim)
                await db.refresh(doc, with_for_update=True)
                if doc.is_deleted or ver.version_number < doc.active_version:
                    job.status = DocumentStatus.CANCELLED.value
                    job.error_message = f"Superseded by newer active version v{doc.active_version}."
                    job.completed_at = datetime.now(UTC)
                    ver.status = DocumentStatus.CANCELLED.value
                    await db.commit()
                    return

                # Parent DocumentChunk rows flushed before FK-referencing metadata/embeddings
                for draft in drafts:
                    ctx_r = ctx_by_id[draft.chunk_id]
                    db.add(
                        DocumentChunk(
                            chunk_id=draft.chunk_id,
                            document_id=doc.id,
                            document_version_id=ver.id,
                            document_version=ver.version_number,
                            tenant_id=doc.tenant_id,
                            source_id=draft.source_id,
                            parent_chunk_id=draft.parent_chunk_id,
                            document_title=draft.document_title,
                            section_heading=draft.section_heading,
                            page_number=draft.page_number,
                            source_location=draft.source_location,
                            character_start=draft.character_start,
                            character_end=draft.character_end,
                            chunk_position=draft.chunk_position,
                            original_text=draft.original_text,
                            generated_context=ctx_r.generated_context,
                            contextualized_text=ctx_r.contextualized_text,
                            token_count=draft.token_count,
                            language=draft.language,
                            content_hash=draft.content_hash,
                            embedding_model_version=embedder.model_name,
                            contextualization_model_version=ctx_r.model_version,
                            access_permissions=[doc.visibility],
                            contains_prompt_injection_signal=draft.contains_prompt_injection_signal,
                        )
                    )
                await db.flush()

                for draft, std_v, ctx_v in zip(drafts, std_vectors, ctx_vectors, strict=True):
                    ctx_r = ctx_by_id[draft.chunk_id]
                    db.add(
                        ContextualMetadata(
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            contextual_summary=ctx_r.generated_context,
                            relevant_entities=ctx_r.relevant_entities,
                            source_references=ctx_r.source_references,
                            insufficient_context=ctx_r.insufficient_context,
                            grounding_score=ctx_r.grounding_score,
                            unsupported_claims=ctx_r.unsupported_claims,
                            prompt_version=ctx_r.prompt_version,
                            model_version=ctx_r.model_version,
                            token_usage_json=ctx_r.token_usage,
                            estimated_cost_usd=ctx_r.estimated_cost_usd,
                        )
                    )
                    std_norm = math.sqrt(sum(x * x for x in std_v))
                    ctx_norm = math.sqrt(sum(x * x for x in ctx_v))
                    db.add(
                        EmbeddingRecord(
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            model_version=embedder.model_name,
                            provider=embedder.provider_name,
                            index_generation=cfg.index_generation,
                            variant="original",
                            dimension=len(std_v),
                            vector_json=std_v,
                            norm=round(std_norm, 6),
                        )
                    )
                    db.add(
                        EmbeddingRecord(
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            model_version=embedder.model_name,
                            provider=embedder.provider_name,
                            index_generation=cfg.index_generation,
                            variant="contextual",
                            dimension=len(ctx_v),
                            vector_json=ctx_v,
                            norm=round(ctx_norm, 6),
                        )
                    )
                    if cfg.is_postgres:
                        await db.flush()
                        await upsert_pgvector_embedding(
                            db,
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            model_version=embedder.model_name,
                            variant="original",
                            vector=std_v,
                            provider=embedder.provider_name,
                            index_generation=cfg.index_generation,
                        )
                        await upsert_pgvector_embedding(
                            db,
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            model_version=embedder.model_name,
                            variant="contextual",
                            vector=ctx_v,
                            provider=embedder.provider_name,
                            index_generation=cfg.index_generation,
                        )
                    if cfg.feature_knowledge_graph and not draft.is_parent_chunk:
                        await index_chunk_into_kg(
                            db,
                            tenant_id=doc.tenant_id,
                            document_id=doc.id,
                            document_version=ver.version_number,
                            chunk_id=draft.chunk_id,
                            original_text=draft.original_text,
                        )

                if cfg.is_postgres:
                    await db.flush()
                    await synchronize_document(db, doc.tenant_id, doc.id)
                # Atomic swap + purge superseded KG edges + transactional outbox event
                await db.execute(
                    update(DocumentVersion)
                    .where(DocumentVersion.document_id == doc.id, DocumentVersion.id != ver.id)
                    .values(is_active=False)
                )
                if cfg.feature_knowledge_graph:
                    await remove_stale_kg_versions(
                        db, tenant_id=doc.tenant_id, document_id=doc.id, active_version=ver.version_number
                    )

                ver.is_active = True
                ver.status = DocumentStatus.READY.value
                ver.embedding_model_version = embedder.model_name
                actual_ctx_model = ctx_results[0].model_version if ctx_results else contextualizer.model_name
                ver.contextualization_model_version = actual_ctx_model
                ver.prompt_version = cfg.contextualizer_prompt_version
                ver.activated_at = datetime.now(UTC)

                doc.active_version = ver.version_number
                doc.status = DocumentStatus.READY.value
                doc.chunk_count = len(drafts)
                doc.error_message = None

                job.status = DocumentStatus.READY.value
                job.stage_progress = 1.0
                job.lease_expires_at = None
                job.completed_at = datetime.now(UTC)
                stage_timings["indexing_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                job.stage_timings_json = dict(stage_timings)

                db.add(
                    TransactionalOutboxEvent(
                        tenant_id=doc.tenant_id,
                        event_type="document.revision.activated",
                        aggregate_id=doc.id,
                        payload_json={"version": ver.version_number, "chunk_count": len(drafts)},
                    )
                )
                await bump_tenant_permission_version(db, doc.tenant_id)
                await db.commit()
                committed_activation = True

                # Publish to live in-memory index after DB commit succeeds
                try:
                    idx_mgr.remove_document(doc.tenant_id, doc.id)
                    for draft, std_v, ctx_v in zip(drafts, std_vectors, ctx_vectors, strict=True):
                        if draft.is_parent_chunk:
                            continue
                        ctx_r = ctx_by_id[draft.chunk_id]
                        idx_mgr.index_chunk(
                            chunk_id=draft.chunk_id,
                            tenant_id=doc.tenant_id,
                            document_id=doc.id,
                            original_text=draft.original_text,
                            contextualized_text=ctx_r.contextualized_text,
                            model_version=embedder.model_name,
                            standard_vector=std_v,
                            contextual_vector=ctx_v,
                        )
                    await asyncio.to_thread(cache.invalidate_tenant, doc.tenant_id)
                except Exception as pub_exc:
                    # DB revision is already safely READY; log for outbox replay instead of falsely marking FAILED
                    logger.error("Post-commit live index publication error for doc %s: %s", doc.id, pub_exc)

                INGESTION_JOBS_TOTAL.labels(status=DocumentStatus.READY.value).inc()
                logger.info("Ingestion job completed", extra={"event": "ingestion_ready", "tenant_id": doc.tenant_id})

            except LostLease:
                await db.rollback()
                return
            except Exception as exc:
                if committed_activation:
                    return
                await db.rollback()
                async with factory() as err_db:
                    await set_tenant_context(err_db, claim.tenant_id)
                    try:
                        await fence(err_db, claim)
                    except LostLease:
                        return
                    ejob = (await err_db.execute(select(IngestionJob).where(IngestionJob.id == job_id))).scalar_one_or_none()
                    if ejob:
                        safe_err = _sanitize_ingestion_error(exc)
                        new_status = DocumentStatus.FAILED.value if ejob.attempts < ejob.max_attempts else DocumentStatus.DEAD_LETTER.value
                        ejob.status = new_status
                        ejob.available_at = datetime.now(UTC) + timedelta(
                            seconds=min(300.0, 5.0 * (2 ** ejob.attempts)) + random.uniform(0.0, 3.0)
                        )
                        ejob.error_message = safe_err
                        ejob.lease_expires_at = None
                        ejob.completed_at = datetime.now(UTC)
                        ever = (
                            await err_db.execute(select(DocumentVersion).where(DocumentVersion.id == ejob.document_version_id))
                        ).scalar_one_or_none()
                        if ever:
                            ever.status = new_status
                            ever.is_active = False
                        edoc = (await err_db.execute(select(Document).where(Document.id == ejob.document_id))).scalar_one_or_none()
                        if edoc and edoc.active_version == 0:
                            edoc.status = new_status
                            edoc.error_message = safe_err
                        err_db.add(
                            IngestionFailure(
                                job_id=ejob.id,
                                tenant_id=ejob.tenant_id,
                                document_id=ejob.document_id,
                                stage=current_stage,
                                error_type=type(exc).__name__,
                                error_detail=safe_err,
                                retryable=ejob.attempts < ejob.max_attempts,
                                quarantined=ejob.attempts >= ejob.max_attempts,
                            )
                        )
                        await err_db.commit()
                INGESTION_JOBS_TOTAL.labels(status=DocumentStatus.FAILED.value).inc()
                logger.error("Ingestion job %s failed at %s: %s", job_id, current_stage, exc)
    finally:
        stop_heartbeat.set()
        if renewal is not None:
            renewal.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewal
        ACTIVE_INGESTION_JOBS.dec()
