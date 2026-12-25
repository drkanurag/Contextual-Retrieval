"""End-to-end authorization-scoped retrieval & caching service."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.citations.validator import AssembledSource
from app.config.settings import get_settings
from app.core.cache import get_cache
from app.core.database import set_tenant_context
from app.core.hashing import build_cache_key
from app.embeddings.providers import get_embedding_provider
from app.indexing.lexical_store import search_bm25
from app.indexing.manager import get_index_manager
from app.indexing.pgvector_store import search_pgvector
from app.models.entities import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
    RetrievalCandidate,
    RetrievalRun,
    User,
)
from app.monitoring.metrics import CACHE_EVENTS_TOTAL, RETRIEVAL_LATENCY_MS, RETRIEVAL_QUERIES_TOTAL
from app.reranking.reranker import RerankInput, get_reranker, rerank_candidates
from app.retrieval.hybrid import FusedCandidate, run_hybrid_retrieval
from app.retrieval.query_processor import ProcessedQuery, process_query
from app.security.authorization import (
    get_tenant_permission_version,
    resolve_authorized_document_ids,
)


@dataclass
class RetrievalPipelineOutput:
    retrieval_run_id: str
    processed_query: ProcessedQuery
    sources: list[AssembledSource]
    hits: list[dict[str, Any]]
    cache_hit: bool
    used_reranker_fallback: bool
    latency_ms: float
    stage_latencies_ms: dict[str, float]
    total_authorized_documents: int


async def execute_retrieval_pipeline(
    db: AsyncSession,
    *,
    user: User,
    query: str,
    top_k: int = 10,
    mode: str = "contextual_hybrid",
    use_reranker: bool = True,
    enable_mmr: bool = True,
    dense_weight: float | None = None,
    bm25_weight: float | None = None,
    rrf_k: int | None = None,
    document_ids: list[str] | None = None,
    conversation_history: list[str] | None = None,
) -> RetrievalPipelineOutput:
    """Execute pre-retrieval authorization, query processing, explicit-mode hybrid search, RRF, and reranking."""
    cfg = get_settings()
    t_start = time.perf_counter()
    await set_tenant_context(db, user.tenant_id)

    auth_doc_ids = await resolve_authorized_document_ids(
        db, user, requested_document_ids=document_ids, ready_only=True
    )
    auth_set = set(auth_doc_ids)
    perm_version = await get_tenant_permission_version(db, user.tenant_id)

    pq = process_query(
        query,
        conversation_history=conversation_history,
        enable_rewriting=cfg.feature_query_rewriting,
    )

    eff_dw = cfg.retrieval_dense_weight if dense_weight is None else dense_weight
    eff_bw = cfg.retrieval_bm25_weight if bm25_weight is None else bm25_weight
    eff_k = cfg.retrieval_rrf_k if rrf_k is None else rrf_k

    cache = get_cache(cfg.cache_backend, cfg.redis_url, cfg.cache_default_ttl_seconds)
    is_bm25_only = mode in ("bm25", "contextual_bm25")
    embedder = None if is_bm25_only else get_embedding_provider(cfg)
    index_identity = (
        f"bm25_only:{cfg.index_generation}"
        if embedder is None
        else f"{embedder.provider_name}:{embedder.model_name}:{embedder.dimension}:{cfg.index_generation}"
    )
    cache_key = build_cache_key(
        namespace="ret",
        tenant_id=user.tenant_id,
        permission_version=perm_version,
        index_version=index_identity,
        prompt_version=f"{cfg.contextualizer_prompt_version}:{cfg.reranker_provider}:{cfg.reranker_model_name}",
        payload={
            "q": pq.effective_query,
            "docs": sorted(auth_doc_ids),
            "top_k": top_k,
            "mode": mode,
            "rr": use_reranker,
            "mmr": enable_mmr,
            "dw": eff_dw,
            "bw": eff_bw,
            "k": eff_k,
        },
    )
    cached_entry = await asyncio.to_thread(cache.get, cache_key)
    cached_hits: list[dict[str, Any]] | None = None
    cached_used_fallback = False
    if cached_entry is not None:
        if (
            isinstance(cached_entry, dict)
            and cached_entry.get("schema_version") == 2
            and isinstance(cached_entry.get("hits"), list)
            and all(isinstance(h, dict) for h in cached_entry["hits"])
        ):
            cached_hits = cached_entry["hits"]
            cached_used_fallback = bool(cached_entry.get("used_reranker_fallback", False))
        else:
            # Evict legacy/malformed cache entries cleanly instead of guessing provenance.
            await asyncio.to_thread(cache.delete, cache_key)
    if cached_hits is not None:
        # Defense-in-depth: revalidate document, active revision, chunk identity and generation.
        cached_chunk_ids = [str(h.get("chunk_id", "")) for h in cached_hits if h.get("chunk_id")]
        live_rows = (
            await db.execute(
                select(DocumentChunk.chunk_id, DocumentChunk.document_id,
                       DocumentChunk.document_version, DocumentChunk.document_version_id,
                       DocumentVersion.index_generation)
                .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
                .join(Document, DocumentChunk.document_id == Document.id)
                .where(
                    DocumentChunk.chunk_id.in_(cached_chunk_ids),
                    DocumentChunk.tenant_id == user.tenant_id,
                    DocumentChunk.document_id.in_(auth_set),
                    Document.is_deleted.is_(False),
                    Document.status == DocumentStatus.READY.value,
                    DocumentVersion.is_active.is_(True),
                    DocumentVersion.index_generation == cfg.index_generation,
                )
            )
        ).all()
        live = {
            str(row[0]): (str(row[1]), int(row[2]), str(row[4]))
            for row in live_rows
        }
        safe_cached = [
            h for h in cached_hits
            if h.get("document_id") in auth_set
            and h.get("chunk_id") in live
            and live[str(h["chunk_id"])][0] == h.get("document_id")
            and live[str(h["chunk_id"])][1] == h.get("document_version")
            and live[str(h["chunk_id"])][2] == cfg.index_generation
        ]
        # If any cached item failed live revision/ACL validation, evict & re-retrieve instead of returning partial stale data.
        if len(safe_cached) < len(cached_hits):
            await asyncio.to_thread(cache.delete, cache_key)
        else:
            CACHE_EVENTS_TOTAL.labels(outcome="hit").inc()
            elapsed = round((time.perf_counter() - t_start) * 1000.0, 3)
            run = RetrievalRun(
                tenant_id=user.tenant_id,
                user_id=user.id,
                query_text=query,
                normalized_query=pq.effective_query,
                intent=pq.intent.value,
                config_json={"mode": mode, "top_k": top_k, "cache_hit": True},
                latency_ms=elapsed,
                stage_latencies_json={"cache_ms": elapsed},
                candidate_count=len(safe_cached),
                cache_hit=True,
            )
            db.add(run)
            await db.flush()
            cached_sources = [
                AssembledSource(
                    source_id=h["source_id"],
                    chunk_id=h["chunk_id"],
                    document_id=h["document_id"],
                    document_version=h["document_version"],
                    title=h["title"],
                    page_number=h["page_number"],
                    section=h["section"],
                    original_text=h["original_text"],
                    source_location=h["source_location"],
                    rerank_score=h.get("rerank_score"),
                    rrf_score=h.get("rrf_score", 0.0),
                    contains_injection_signal=bool(h.get("contains_injection_signal", False)),
                )
                for h in safe_cached
            ]
            RETRIEVAL_QUERIES_TOTAL.labels(mode=mode, intent=pq.intent.value).inc()
            return RetrievalPipelineOutput(
                retrieval_run_id=run.id,
                processed_query=pq,
                sources=cached_sources,
                hits=safe_cached,
                cache_hit=True,
                used_reranker_fallback=cached_used_fallback,
                latency_ms=elapsed,
                stage_latencies_ms={"cache_ms": elapsed},
                total_authorized_documents=len(auth_doc_ids),
            )

    CACHE_EVENTS_TOTAL.labels(outcome="miss").inc()
    idx_mgr = get_index_manager()
    if cfg.is_postgres:
        # Production path: execute HNSW-indexed cosine-distance search directly in PostgreSQL
        variant = "contextual" if mode.startswith("contextual_") else "original"
        use_dense = mode in ("dense", "hybrid", "contextual_dense", "contextual_hybrid")
        use_bm25 = mode in ("bm25", "hybrid", "contextual_bm25", "contextual_hybrid")
        pg_hits = []
        stage_ms: dict[str, float] = {}
        if use_dense:
            if embedder is None:
                embedder = get_embedding_provider(cfg)
            q_vec = await asyncio.to_thread(embedder.embed_query, pq.effective_query)
            t_pg = time.perf_counter()
            pg_hits = await search_pgvector(
                db,
                query_vector=q_vec,
                tenant_id=user.tenant_id,
                authorized_doc_ids=auth_set,
                model_version=embedder.model_name,
                variant=variant,
                top_k=max(top_k, cfg.reranker_top_n if use_reranker else top_k),
                min_score=cfg.retrieval_min_dense_similarity,
                provider=embedder.provider_name,
                index_generation=cfg.index_generation,
            )
            stage_ms["pgvector_ms"] = round((time.perf_counter() - t_pg) * 1000.0, 3)
        if use_bm25:
            t_b = time.perf_counter()
            bm25_hits = await search_bm25(
                db,
                query=pq.effective_query,
                tenant_id=user.tenant_id,
                authorized_doc_ids=auth_set,
                variant=variant,
                generation=cfg.index_generation,
                top_k=max(top_k * 3, 30),
            )
            bm25_ms = round((time.perf_counter() - t_b) * 1000.0, 3)
            from app.retrieval.hybrid import reciprocal_rank_fusion

            ranked_lists = []
            weights = []
            if pg_hits:
                ranked_lists.append([h.chunk_id for h in pg_hits])
                weights.append(eff_dw)
            if bm25_hits:
                ranked_lists.append([h.chunk_id for h in bm25_hits])
                weights.append(eff_bw)
            fused_pairs = reciprocal_rank_fusion(ranked_lists, weights=weights, k=eff_k) if ranked_lists else []
            d_map = {h.chunk_id: h for h in pg_hits}
            b_map = {h.chunk_id: h for h in bm25_hits}
            pg_candidates = [
                FusedCandidate(
                    chunk_id=cid,
                    dense_rank=d_map[cid].rank if cid in d_map else None,
                    dense_score=d_map[cid].score if cid in d_map else None,
                    bm25_rank=b_map[cid].rank if cid in b_map else None,
                    bm25_score=b_map[cid].score if cid in b_map else None,
                    rrf_score=round(sc, 6),
                    final_rank=i,
                    matched_terms=b_map[cid].matched_terms if cid in b_map else [],
                )
                for i, (cid, sc) in enumerate(fused_pairs[: max(top_k, cfg.reranker_top_n)], start=1)
            ]
            stage_ms["bm25_ms"] = bm25_ms
        else:
            pg_candidates = [
                FusedCandidate(
                    chunk_id=h.chunk_id,
                    dense_rank=h.rank,
                    dense_score=h.score,
                    rrf_score=0.0,
                    final_rank=h.rank,
                )
                for h in pg_hits
            ]
        candidates = pg_candidates
        used_ctx_index = mode.startswith("contextual_")
    else:
        await idx_mgr.hydrate_from_db(db)
        hybrid_res = await run_hybrid_retrieval(
            processed_query=pq,
            tenant_id=user.tenant_id,
            authorized_doc_ids=auth_set,
            index_manager=idx_mgr,
            embedding_provider=embedder,
            top_k=max(top_k, cfg.reranker_top_n if use_reranker else top_k),
            dense_weight=eff_dw,
            bm25_weight=eff_bw,
            rrf_k=eff_k,
            min_dense_similarity=cfg.retrieval_min_dense_similarity,
            min_score_threshold=cfg.retrieval_min_score_threshold,
            mode=mode,
        )
        stage_ms = dict(hybrid_res.stage_latencies_ms)
        candidates = hybrid_res.candidates
        used_ctx_index = hybrid_res.used_contextual_index

    chunk_rows: dict[str, DocumentChunk] = {}
    if candidates:
        cids = [c.chunk_id for c in candidates]
        stmt = (
            select(DocumentChunk)
            .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.chunk_id.in_(cids),
                DocumentChunk.tenant_id == user.tenant_id,
                DocumentChunk.document_id.in_(auth_set),
                Document.is_deleted.is_(False),
                Document.status == DocumentStatus.READY.value,
                DocumentVersion.is_active.is_(True),
            )
        )
        for ch in (await db.execute(stmt)).scalars().all():
            chunk_rows[ch.chunk_id] = ch
        candidates = [c for c in candidates if c.chunk_id in chunk_rows]

    used_fallback = False
    if use_reranker and candidates:
        reranker = get_reranker(cfg)
        rr_inputs = [
            RerankInput(
                candidate=c,
                text=(
                    chunk_rows[c.chunk_id].contextualized_text
                    if used_ctx_index
                    else chunk_rows[c.chunk_id].original_text
                ),
                title=chunk_rows[c.chunk_id].document_title,
                section=chunk_rows[c.chunk_id].section_heading,
            )
            for c in candidates
        ]
        candidates, rr_ms, used_fallback = await rerank_candidates(
            query=pq.effective_query,
            inputs=rr_inputs,
            top_k=top_k,
            reranker=reranker,
            enable_mmr=enable_mmr,
            mmr_lambda=cfg.retrieval_mmr_lambda,
            timeout_seconds=cfg.reranker_timeout_seconds,
        )
        stage_ms["rerank_ms"] = rr_ms
    else:
        candidates = candidates[:top_k]

    hits: list[dict[str, Any]] = []
    sources: list[AssembledSource] = []
    for idx, cand in enumerate(candidates, start=1):
        ch = chunk_rows[cand.chunk_id]
        sid = f"S{idx}"
        hits.append(
            {
                "source_id": sid,
                "chunk_id": ch.chunk_id,
                "document_id": ch.document_id,
                "document_version": ch.document_version,
                "title": ch.document_title,
                "section": ch.section_heading,
                "page_number": ch.page_number,
                "source_location": ch.source_location,
                "original_text": ch.original_text,
                "generated_context": ch.generated_context,
                "dense_rank": cand.dense_rank,
                "dense_score": cand.dense_score,
                "bm25_rank": cand.bm25_rank,
                "bm25_score": cand.bm25_score,
                "rrf_score": cand.rrf_score,
                "rerank_score": cand.rerank_score,
                "final_rank": idx,
                "matched_terms": cand.matched_terms,
                "contains_injection_signal": ch.contains_prompt_injection_signal,
            }
        )
        sources.append(
            AssembledSource(
                source_id=sid,
                chunk_id=ch.chunk_id,
                document_id=ch.document_id,
                document_version=ch.document_version,
                title=ch.document_title,
                page_number=ch.page_number,
                section=ch.section_heading,
                original_text=ch.original_text,
                source_location=ch.source_location,
                rerank_score=cand.rerank_score,
                rrf_score=cand.rrf_score,
                contains_injection_signal=ch.contains_prompt_injection_signal,
            )
        )

    elapsed = round((time.perf_counter() - t_start) * 1000.0, 3)

    run = RetrievalRun(
        tenant_id=user.tenant_id,
        user_id=user.id,
        query_text=query,
        normalized_query=pq.effective_query,
        intent=pq.intent.value,
        config_json={
            "mode": mode,
            "used_contextual_index": used_ctx_index,
            "vector_backend": "pgvector" if cfg.is_postgres else "in_memory",
            "top_k": top_k,
            "use_reranker": use_reranker,
            "dense_weight": eff_dw,
            "bm25_weight": eff_bw,
            "rrf_k": eff_k,
        },
        latency_ms=elapsed,
        stage_latencies_json=stage_ms,
        candidate_count=len(hits),
        cache_hit=False,
    )
    db.add(run)
    await db.flush()
    for idx, cand in enumerate(candidates, start=1):
        ch = chunk_rows[cand.chunk_id]
        db.add(
            RetrievalCandidate(
                retrieval_run_id=run.id,
                tenant_id=user.tenant_id,
                chunk_id=ch.chunk_id,
                document_id=ch.document_id,
                document_version=ch.document_version,
                dense_rank=cand.dense_rank,
                dense_score=cand.dense_score,
                bm25_rank=cand.bm25_rank,
                bm25_score=cand.bm25_score,
                rrf_score=cand.rrf_score,
                rerank_score=cand.rerank_score,
                final_rank=idx,
            )
        )
    await db.flush()

    if not used_fallback:
        cache_envelope = {
            "schema_version": 2,
            "hits": hits,
            "used_reranker_fallback": False,
            "requested_reranker": f"{cfg.reranker_provider}:{cfg.reranker_model_name}" if use_reranker else "none",
            "index_generation": cfg.index_generation,
        }
        await asyncio.to_thread(cache.set, cache_key, cache_envelope, cfg.cache_default_ttl_seconds)
    RETRIEVAL_QUERIES_TOTAL.labels(mode=mode, intent=pq.intent.value).inc()
    RETRIEVAL_LATENCY_MS.labels(mode=mode).observe(elapsed)

    return RetrievalPipelineOutput(
        retrieval_run_id=run.id,
        processed_query=pq,
        sources=sources,
        hits=hits,
        cache_hit=False,
        used_reranker_fallback=used_fallback,
        latency_ms=elapsed,
        stage_latencies_ms=stage_ms,
        total_authorized_documents=len(auth_doc_ids),
    )
